#!/usr/bin/env python3
"""ENS_RANK_E1 sequence members (TCN, GRU) trained walk-forward in the isolated torch venv (numpy + torch only; no network, no repo imports). Fixed
settings from the frozen protocol; refit every 26 evaluation origins on rows matured before the refit origin (j + 22 <= s); first fit 6 epochs, warm
starts 3 epochs; 3 seeds; output: per-row scores for the exposed origins (predictions-seq.npz). Usage: python ens_rank_e1_train.py <ens-rank-e1 dir>"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

OUT = Path(sys.argv[1])
REFIT, EP_FIRST, EP_WARM, BATCH, LR, WD, SEEDS = 26, 6, 3, 512, 1e-3, 1e-5, 3


class TCN(nn.Module):
    def __init__(self, c_in=4, ch=32):
        super().__init__()
        self.inp = nn.Conv1d(c_in, ch, 1)
        self.blocks = nn.ModuleList()
        for d in (1, 2, 4, 8):
            self.blocks.append(nn.ModuleDict({"c1": nn.Conv1d(ch, ch, 3, dilation=d), "c2": nn.Conv1d(ch, ch, 3, dilation=d)}))
        self.dil = (1, 2, 4, 8)
        self.head = nn.Linear(ch, 1)

    def forward(self, x):                                     # x (B, T, C)
        h = self.inp(x.transpose(1, 2))
        for b, d in zip(self.blocks, self.dil):
            pad = 2 * d
            z = torch.relu(b["c1"](nn.functional.pad(h, (pad, 0))))
            z = b["c2"](nn.functional.pad(z, (pad, 0)))
            h = torch.relu(h + z)                              # causal residual block
        return self.head(h[:, :, -1]).squeeze(-1)


class GRU(nn.Module):
    def __init__(self, c_in=4, hid=32):
        super().__init__()
        self.g = nn.GRU(c_in, hid, batch_first=True)
        self.head = nn.Linear(hid, 1)

    def forward(self, x):
        o, _ = self.g(x)
        return self.head(o[:, -1]).squeeze(-1)


def main():
    dev = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    z = np.load(OUT / "tensor.npz")
    X, iv, lab, exposed = z["X"].astype(np.float32), z["i"], z["lab"], z["exposed"]
    grid = np.unique(iv)
    out = {a: np.full((SEEDS, len(iv)), np.nan, np.float32) for a in ("TCN", "GRU")}
    for arch, cls in (("TCN", TCN), ("GRU", GRU)):
        for seed in range(SEEDS):
            torch.manual_seed(seed)
            np.random.seed(seed)
            model = cls().to(dev)
            opt = torch.optim.Adam(model.parameters(), lr=LR, weight_decay=WD)
            first = True
            t0 = time.time()
            for n_, s in enumerate(exposed):
                if n_ % REFIT == 0:
                    tr_o = grid[grid + 22 <= s]
                    tr = np.isin(iv, tr_o) & np.isfinite(lab)
                    idx = np.where(tr)[0]
                    model.train()
                    for _ in range(EP_FIRST if first else EP_WARM):
                        np.random.shuffle(idx)
                        for b in range(0, len(idx), BATCH):
                            bi = idx[b: b + BATCH]
                            xb = torch.from_numpy(X[bi]).to(dev)
                            yb = torch.from_numpy(lab[bi]).to(dev)
                            loss = ((model(xb) - yb) ** 2).mean()
                            opt.zero_grad()
                            loss.backward()
                            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                            opt.step()
                    first = False
                    model.eval()
                m = np.where(iv == s)[0]
                with torch.no_grad():
                    out[arch][seed, m] = model(torch.from_numpy(X[m]).to(dev)).float().cpu().numpy()
            print(arch, "seed", seed, "done", round(time.time() - t0), "s", flush=True)
    np.savez_compressed(OUT / "predictions-seq.npz", TCN=out["TCN"], GRU=out["GRU"], i=iv)
    print("saved", flush=True)


if __name__ == "__main__":
    main()
