"""Per-provider usage ledger: what was used today (UTC day), what each provider has left by OUR conservative reckoning, and whether a provider is switched off. Persisted atomically (0600) in the
workspace. Provider-reported usage is preferred; estimates are labelled as estimates and only ever used to STOP early, never as billing evidence."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path

# Conservative published/observed free limits. Cloudflare counts Neurons, not tokens; the per-million-token Neuron rates below are the published ones where known and a deliberately HIGH default otherwise.
LIMITS = {
    "groq": {"rpd": 1000, "tpd": 200_000, "rpm": 30, "tpm": 8000},                         # observed on the owner's account (x-ratelimit headers) and Groq's table
    "openrouter": {"rpd": 50, "rpm": 20},                                                   # free models with fewer than 10 credits purchased (openrouter.ai/docs/api-reference/limits)
    "cloudflare": {"neurons_per_day": 10_000, "rpm": 20, "tpm": 6000},
}
SAFETY = 0.9                                                                               # stop at 90% of a daily allowance: estimates are not exact
NEURONS_PER_M = {"@cf/meta/llama-3.2-1b-instruct": (2457, 18252)}                           # (input, output) per million tokens, published
NEURONS_DEFAULT_PER_M = (60_000, 300_000)                                                   # unknown model: assume expensive


def neurons_estimate(model: str, tin: int, tout: int) -> float:
    i, o = NEURONS_PER_M.get(model, NEURONS_DEFAULT_PER_M)
    return tin * i / 1e6 + tout * o / 1e6


class Ledger:
    def __init__(self, path: Path | None, clock=lambda: datetime.now(timezone.utc)):
        self.path, self.clock, self._lock = path, clock, threading.Lock()
        self.data: dict = {}
        self._load()

    def _day(self) -> str:
        return self.clock().strftime("%Y-%m-%d")

    @contextlib.contextmanager
    def _locked(self):
        """Serialises read-modify-write across THREADS and across PROCESSES (the server and `ai test` share one file): reload, change, save."""
        with self._lock:
            if not self.path:
                yield
                return
            lock_fd = os.open(self.path.with_name(self.path.name + ".lock"), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX)
                self._load()
                yield
            finally:
                os.close(lock_fd)                                                             # closing releases the lock

    @staticmethod
    def _clean(d: object, day: str) -> dict:
        """Whatever is on disk is untrusted: anything malformed is dropped, numbers are coerced to non-negative finite values."""
        provs = d.get("providers") if isinstance(d, dict) and d.get("day") == day else None
        out = {"day": day, "providers": {}}
        if not isinstance(provs, dict):
            return out
        num = lambda v, f=int: f(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e12 else f(0)      # noqa: E731
        for k, p in provs.items():
            if not isinstance(k, str) or not isinstance(p, dict):
                continue
            recent = p.get("recent") if isinstance(p.get("recent"), list) else []
            out["providers"][k] = {"requests": num(p.get("requests")), "ok": num(p.get("ok")), "failed": num(p.get("failed")), "tokens_in": num(p.get("tokens_in")), "tokens_out": num(p.get("tokens_out")),
                                   "neurons_est": num(p.get("neurons_est"), float), "tool_rejections": num(p.get("tool_rejections")), "last_error": p.get("last_error") if isinstance(p.get("last_error"), str) else None,
                                   "disabled": p.get("disabled") if isinstance(p.get("disabled"), str) else None, "recent": [bool(x) for x in recent[-20:]]}
        return out

    def _load(self) -> None:
        try:
            d = json.loads(self.path.read_text()) if self.path and self.path.is_file() else {}
        except (OSError, ValueError):
            d = {}
        self.data = self._clean(d, self._day())

    def _p(self, provider: str) -> dict:
        if self.data.get("day") != self._day():
            self.data = {"day": self._day(), "providers": {}}
        return self.data["providers"].setdefault(provider, {"requests": 0, "ok": 0, "failed": 0, "tokens_in": 0, "tokens_out": 0, "neurons_est": 0.0, "tool_rejections": 0, "last_error": None,
                                                              "disabled": None, "recent": []})

    def _save(self) -> None:
        """Best effort: a failure to record usage must never lose the user's answer. Unique temp name, exclusive create, no symlink following."""
        if not self.path:
            return
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(self.data, f)
            os.replace(tmp, self.path)
        except OSError:
            with contextlib.suppress(OSError):
                tmp.unlink()

    def record(self, provider: str, *, attempts: int, ok: bool, tokens_in: int = 0, tokens_out: int = 0, model: str = "", error: str | None = None, tool_rejections: int = 0) -> None:
        with self._locked():
            p = self._p(provider)
            p["requests"] += attempts
            p["ok" if ok else "failed"] += 1
            p["tokens_in"] += tokens_in
            p["tokens_out"] += tokens_out
            p["tool_rejections"] += tool_rejections
            if provider == "cloudflare":
                p["neurons_est"] = round(p["neurons_est"] + neurons_estimate(model, tokens_in, tokens_out), 1)
            p["last_error"] = error
            p["recent"] = (p["recent"] + [bool(ok)])[-20:]
            self._save()

    def disable(self, provider: str, reason: str) -> None:
        with self._locked():
            self._p(provider)["disabled"] = reason                                          # until the next UTC day: a billing demand is never retried
            self._save()

    def can_send(self, provider: str, need_requests: int = 3, need_tokens: int = 3000) -> tuple[bool, str]:
        with self._locked():
            p, lim = self._p(provider), LIMITS.get(provider, {})
            if p["disabled"]:
                return False, f"switched off today: {p['disabled']}"
            if "rpd" in lim and p["requests"] + need_requests > lim["rpd"] * SAFETY:
                return False, f"daily request allowance nearly used ({p['requests']} of {lim['rpd']})"
            if "tpd" in lim and p["tokens_in"] + p["tokens_out"] + need_tokens > lim["tpd"] * SAFETY:
                return False, f"daily token allowance nearly used ({p['tokens_in'] + p['tokens_out']} of {lim['tpd']})"
            if "neurons_per_day" in lim and p["neurons_est"] + neurons_estimate("", need_tokens * 0.6, need_tokens * 0.4) > lim["neurons_per_day"] * SAFETY:
                return False, f"estimated Neurons for today nearly used ({p['neurons_est']:.0f} of {lim['neurons_per_day']})"
            return True, "within today's allowance"

    def snapshot(self, provider: str) -> dict:
        with self._locked():
            p = dict(self._p(provider))
            recent = p.pop("recent")
            p["recent_success_rate"] = round(sum(recent) / len(recent), 2) if recent else None
            p["limits"] = LIMITS.get(provider, {})
            p["day"] = self.data["day"]
            return p
