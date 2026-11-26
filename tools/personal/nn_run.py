#!/usr/bin/env python3
"""Walk-forward neural candidates (docs/forecasting/preregistration-long-v4.json). Runs in the isolated torch venv (numpy + torch only; no network, no repo imports) on the tensors from nn_prepare.py.

Fixed configuration, nothing tuned. Each refit (every 126 sessions, from the first origin with >= 200 matured training origins) trains on origins whose 20-session label has MATURED before the refit origin
(origin_session + 1 + 20 + embargo(1) <= refit_session); later refits warm-start from the same seed's previous weights (earlier data only). Scores for EVERY weekly origin from the first one on are written, including
the most recent origins whose labels do not exist yet (so the same file feeds the prospective journal). Three seeds; the saved score is the per-seed rank-normalised score; averaging happens in the evaluator.

Architectures are independent re-implementations written for this study (the official StockMixer / MASTER repositories state no licence, so no code was copied)."""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.forecast.nnprotocol import EMBARGO, H, matured, rank_target   # noqa: E402,F401

REFIT, MIN_TRAIN = 126, 200
EPOCHS_FIRST, EPOCHS_WARM, BATCH, LR, WD, CLIP, ALPHA = 24, 8, 8, 1e-3, 1e-5, 1.0, 0.1
SEEDS = 3
ARCHS = ("SM", "SM_NOSTOCK", "SM_NOLIQ", "MASTER", "GRU", "DIVINE_STYLE")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# --- architectures ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

class TriU(nn.Module):
    """output[..., i] = sum_{j<=i} W[i, j] x[..., j] + b[i]: causal mixing along the last axis (equivalent to one Linear(i+1, 1) per position, vectorised)."""
    def __init__(self, n: int):
        super().__init__()
        w = torch.zeros(n, n)
        for i in range(n):
            bound = 1.0 / math.sqrt(i + 1)
            w[i, : i + 1] = (torch.rand(i + 1) * 2 - 1) * bound
        self.weight, self.bias = nn.Parameter(w), nn.Parameter(torch.zeros(n))
        self.register_buffer("mask", torch.tril(torch.ones(n, n)))

    def forward(self, x):
        return F.linear(x, self.weight * self.mask, self.bias)


class Block(nn.Module):
    def __init__(self, d: int, h: int):
        super().__init__()
        self.a, self.b = nn.Linear(d, h), nn.Linear(h, d)

    def forward(self, x):
        return self.b(F.gelu(self.a(x)))


class Mixer2d(nn.Module):
    """layer-norm -> causal time mixing -> residual -> layer-norm -> channel (indicator) mixing -> residual."""
    def __init__(self, t: int, c: int):
        super().__init__()
        self.ln1, self.ln2 = nn.LayerNorm([t, c]), nn.LayerNorm([t, c])
        self.time, self.chan = TriU(t), Block(c, c)

    def forward(self, x):                                  # x: (M, T, C)
        z = self.time(self.ln1(x).transpose(1, 2)).transpose(1, 2)
        z = self.ln2(z + x)
        return z + self.chan(z)


class StockMixer(nn.Module):
    def __init__(self, slots: int, t: int, c: int, market: int = 20, stock_mixing: bool = True, recon: bool = False):
        super().__init__()
        self.t, self.c, self.stock_mixing, self.recon = t, c, stock_mixing, recon
        self.conv = nn.Conv1d(c, c, kernel_size=2, stride=2)
        self.m_full, self.m_scale = Mixer2d(t, c), Mixer2d(t // 2, c)
        self.chan_fc = nn.Linear(c, 1)
        width = t * 2 + t // 2
        self.time_fc = nn.Linear(width, 1)
        if stock_mixing:
            self.ln_stock = nn.LayerNorm(slots)
            self.s1, self.s2 = nn.Linear(slots, market), nn.Linear(market, slots)
            self.time_fc2 = nn.Linear(width, 1)
        if recon:
            self.dec = nn.Linear(width, t)

    def encode(self, x, mask):                              # x: (B,N,T,C); mask: (B,N)
        B, N = x.shape[:2]
        z = x.reshape(B * N, self.t, self.c)
        s = self.conv(z.transpose(1, 2)).transpose(1, 2)
        y = torch.cat([z, self.m_full(z), self.m_scale(s)], dim=1)       # (BN, 2T + T/2, C)
        y = self.chan_fc(y).squeeze(-1).reshape(B, N, -1)
        return y * mask.unsqueeze(-1)

    def forward(self, x, mask, ctx=None):
        y = self.encode(x, mask)
        out = self.time_fc(y).squeeze(-1)
        if self.stock_mixing:
            z = self.ln_stock(y.transpose(1, 2))                        # (B, width, slots): mix across securities
            z = self.s2(F.hardswish(self.s1(z))).transpose(1, 2) * mask.unsqueeze(-1)
            out = out + self.time_fc2(z).squeeze(-1)
        return out, (self.dec(y) if self.recon else None)


class Master(nn.Module):
    """market-guided feature gating -> per-stock temporal self-attention -> cross-stock self-attention (padding-masked) -> score."""
    def __init__(self, t: int, c: int, d: int = 32, heads: int = 2):
        super().__init__()
        self.gate = nn.Linear(3, c)
        self.inp = nn.Linear(c, d)
        self.pos = nn.Parameter(torch.zeros(1, t, d))
        self.temporal = nn.TransformerEncoderLayer(d, heads, 2 * d, dropout=0.1, batch_first=True, norm_first=True)
        self.cross = nn.MultiheadAttention(d, heads, batch_first=True)
        self.ln = nn.LayerNorm(d)
        self.head = nn.Linear(d, 1)
        self.c = c

    def forward(self, x, mask, ctx):
        B, N, T, C = x.shape
        g = self.c * torch.softmax(self.gate(ctx), dim=-1)               # (B, C), mean 1
        z = self.inp(x * g[:, None, None, :]).reshape(B * N, T, -1) + self.pos
        z = self.temporal(z)[:, -1].reshape(B, N, -1)
        a, _ = self.cross(z, z, z, key_padding_mask=~mask, need_weights=False)
        z = self.ln(z + torch.nan_to_num(a))
        return self.head(z).squeeze(-1) * mask, None


class Gru(nn.Module):
    def __init__(self, c: int, d: int = 32):
        super().__init__()
        self.rnn = nn.GRU(c, d, num_layers=2, batch_first=True)
        self.head = nn.Linear(d, 1)

    def forward(self, x, mask, ctx=None):
        B, N, T, C = x.shape
        o, _ = self.rnn(x.reshape(B * N, T, C))
        return self.head(o[:, -1]).reshape(B, N) * mask, None


def build(arch: str, slots: int, t: int, c: int) -> tuple[nn.Module, list[int]]:
    """returns the model and the list of channel columns it reads (SM_NOLIQ drops the last channel)."""
    cols = list(range(c))
    if arch == "SM":
        return StockMixer(slots, t, c), cols
    if arch == "SM_NOSTOCK":
        return StockMixer(slots, t, c, stock_mixing=False), cols
    if arch == "SM_NOLIQ":
        cols = cols[:-1]
        return StockMixer(slots, t, len(cols)), cols
    if arch == "DIVINE_STYLE":
        return StockMixer(slots, t, c, recon=True), cols
    if arch == "MASTER":
        return Master(t, c), cols
    if arch == "GRU":
        return Gru(c), cols
    raise KeyError(arch)


def loss_fn(pred, y, ok):
    w = ok.float()
    n = w.sum().clamp(min=1.0)
    mse = (((pred - y) ** 2) * w).sum() / n
    dp = pred.unsqueeze(2) - pred.unsqueeze(1)
    dy = y.unsqueeze(2) - y.unsqueeze(1)
    pw = w.unsqueeze(2) * w.unsqueeze(1)
    rank = (F.relu(-dp * dy) * pw).sum() / pw.sum().clamp(min=1.0)
    return mse + ALPHA * rank


def train_steps(model, arch, cols, data, pool, epochs, seed, dev):
    seq, elig, ctx, ytar, yok = data
    opt = torch.optim.Adam(model.parameters(), lr=LR, weight_decay=WD)
    g = np.random.default_rng(seed)
    model.train()
    last = float("nan")
    for _ in range(epochs):
        order = g.permutation(pool)
        for b in range(0, len(order), BATCH):
            ix = torch.as_tensor(order[b: b + BATCH], device=dev)
            x = seq[ix][..., cols].float()
            m = elig[ix]
            xin = x
            tgt_c = None
            if arch == "DIVINE_STYLE":
                tgt_c = int(g.integers(0, x.shape[-1]))
                xin = x.clone()
                xin[..., tgt_c] = 0.0
            pred, rec = model(xin, m, ctx[ix])
            loss = loss_fn(pred, ytar[ix], yok[ix])
            if rec is not None:
                mm = m.float().unsqueeze(-1)
                loss = loss + 0.1 * (((rec - x[..., tgt_c]) ** 2) * mm).sum() / (mm.sum() * rec.shape[-1]).clamp(min=1.0)
            if not torch.isfinite(loss):
                raise FloatingPointError("non-finite loss")
            opt.zero_grad()
            loss.backward()
            nn.utils.clip_grad_value_(model.parameters(), CLIP)
            opt.step()
            last = float(loss.detach())
    return last


@torch.no_grad()
def predict(model, cols, data, rows, dev):
    seq, elig, ctx, _, _ = data
    model.eval()
    out = []
    for b in range(0, len(rows), 16):
        ix = torch.as_tensor(rows[b: b + 16], device=dev)
        pred, _ = model(seq[ix][..., cols].float(), elig[ix], ctx[ix])
        out.append(pred.float().cpu().numpy())
    return np.concatenate(out)


def run(arch: str, inputs: Path, out: Path, device: str, first_n: int | None = None, y_override: np.ndarray | None = None) -> dict:
    z = np.load(inputs, allow_pickle=False)
    origins, seq_np, elig_np, ctx_np = z["origins"], z["seq"], z["elig"], z["ctx"]
    y_raw = z["y"] if y_override is None else y_override
    n_o, N, T, C = seq_np.shape
    dev = torch.device(device)
    tg = np.zeros((n_o, N), dtype=np.float32)
    ok = np.zeros((n_o, N), dtype=bool)
    for k in range(n_o):
        tg[k], ok[k] = rank_target(y_raw[k], elig_np[k])
    data = (torch.as_tensor(seq_np, device=dev), torch.as_tensor(elig_np, device=dev), torch.as_tensor(ctx_np, device=dev), torch.as_tensor(tg, device=dev), torch.as_tensor(ok, device=dev))
    first = next(k for k in range(n_o) if len(matured(origins, int(origins[k]))) >= MIN_TRAIN)
    last_idx = n_o if first_n is None else min(n_o, first + first_n)
    scores = np.full((SEEDS, n_o, N), np.nan, dtype=np.float32)
    models: list = [None] * SEEDS
    refit_at, nfit = None, 0
    meta = {"arch": arch, "first_scored_origin": str(z["dates"][first]), "fits": []}
    for k in range(first, last_idx):
        s = int(origins[k])
        if refit_at is None or s - refit_at >= REFIT:
            pool = matured(origins, s)
            pool = pool[ok[pool].sum(1) >= 20]
            t0 = time.time()
            losses = []
            for sd in range(SEEDS):
                torch.manual_seed(10_000 * (sd + 1) + nfit)
                if models[sd] is None:
                    models[sd], cols = build(arch, N, T, C)
                    models[sd].to(dev)
                    ep = EPOCHS_FIRST
                else:
                    ep = EPOCHS_WARM
                losses.append(train_steps(models[sd], arch, cols, data, pool, ep, seed=1000 * sd + nfit, dev=dev))
            refit_at, nfit = s, nfit + 1
            meta["fits"].append({"origin": str(z["dates"][k]), "train_origins": int(len(pool)), "final_loss": [round(x, 4) for x in losses], "seconds": round(time.time() - t0, 1)})
            log(arch, "refit", z["dates"][k], "pool", len(pool), "loss", [round(x, 3) for x in losses], f"{time.time() - t0:.0f}s")
        for sd in range(SEEDS):
            p = predict(models[sd], cols, data, np.array([k]), dev)[0]
            p = np.where(elig_np[k], p, np.nan)
            ee = np.isfinite(p)
            if ee.sum() >= 20:
                r = np.full(N, np.nan, dtype=np.float32)
                order = np.argsort(np.argsort(p[ee], kind="stable"), kind="stable")
                r[ee] = ((order + 0.5) / ee.sum() - 0.5).astype(np.float32)
                scores[sd, k] = r
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, scores=scores, origins=origins, dates=z["dates"], first=first)
    out.with_suffix(".json").write_text(json.dumps(meta, indent=1))
    return meta


def selftest(inputs: Path, device: str) -> None:
    """Poison test: change every label that is NOT matured at a refit and require identical scores (training must not read them). Uses a tiny slice and the cheapest architecture."""
    import tempfile
    z = np.load(inputs, allow_pickle=False)
    origins = z["origins"]
    first = next(k for k in range(len(origins)) if len(matured(origins, int(origins[k]))) >= MIN_TRAIN)
    cut = first + 3
    s_cut = int(origins[first])
    y2 = z["y"].copy()
    unmatured = np.where(origins + 1 + H + EMBARGO > s_cut)[0]
    y2[unmatured] = np.random.default_rng(1).standard_normal(y2[unmatured].shape).astype(np.float32)
    global EPOCHS_FIRST
    EPOCHS_FIRST = 2
    with tempfile.TemporaryDirectory() as d:
        a = run("GRU", inputs, Path(d) / "a.npz", device, first_n=3)
        b = run("GRU", inputs, Path(d) / "b.npz", device, first_n=3, y_override=y2)
        sa, sb = np.load(Path(d) / "a.npz")["scores"], np.load(Path(d) / "b.npz")["scores"]
    m = np.isfinite(sa)
    same = bool(np.allclose(sa[m], sb[m], atol=1e-5, equal_nan=True)) and m.any()
    log("selftest: scores identical when every unmatured label is replaced by noise:", same, "| scored cells", int(m.sum()))
    if not same:
        raise SystemExit("LEAK: scores depend on unmatured labels")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", type=Path, required=True)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--arch", choices=ARCHS)
    ap.add_argument("--device", default="mps")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--profile", choices=("base", "long"), default="base")
    a = ap.parse_args()
    if a.profile == "long":
        EPOCHS_FIRST, EPOCHS_WARM = 120, 40            # pre-registered amendment V4-A1: the base profile under-fits (training loss ~1.0 for GRU/MASTER/SM_NOSTOCK)
    if a.selftest:
        selftest(a.inputs, a.device)
    else:
        run(a.arch, a.inputs, a.out, a.device)
