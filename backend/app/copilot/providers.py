"""Provider registry, per-provider secrets and data grants, and runtime construction for the free-model router.

Every provider has ITS OWN key file (`secrets/<provider>.env`, 0600) and ITS OWN data grant (`ai-data-grant-<provider>.json`): the owner's Groq grant never authorises Cloudflare or OpenRouter. A
provider is READY only with a key, an explicit grant, the owner's no-billing attestation (Cloudflare, OpenRouter), a positive zero-cost verification of the chosen model and quota left today."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from app.copilot import config as C
from app.copilot import groq_client as G
from app.copilot import usage as U
from app.copilot import zero_cost as Z

SPECS = {
    "groq": {"label": "Groq", "base": G.BASE, "hosts": ("api.groq.com",), "auto": True, "order_note": "primary (already live-verified)"},
    "cloudflare": {"label": "Cloudflare Workers AI", "base": "https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1", "hosts": ("api.cloudflare.com",), "auto": True,
                   "order_note": "free fallback: 10,000 Neurons a day, requests fail beyond it"},
    "openrouter": {"label": "OpenRouter (:free models)", "base": "https://openrouter.ai/api/v1", "hosts": ("openrouter.ai",), "auto": True,
                   "order_note": "reserve fallback: 50 free requests a day unless credits were bought (never done here)"},
    "nvidia_build": {"label": "NVIDIA Build", "base": "https://integrate.api.nvidia.com/v1", "hosts": ("integrate.api.nvidia.com",), "auto": False,
                     "order_note": "evaluation only: NVIDIA's terms limit the hosted endpoints to prototyping and testing; never used automatically"},
}
KEY_SHAPES = {"cloudflare": re.compile(r"[A-Za-z0-9_\-]{30,80}"), "openrouter": re.compile(r"sk-or-[A-Za-z0-9_\-]{20,120}")}
ACCOUNT_SHAPE = re.compile(r"[0-9a-f]{32}")
MODEL_SHAPE = re.compile(r"[A-Za-z0-9@._/:\-]{3,100}")
CF_PREFERENCE = ("@cf/openai/gpt-oss-120b", "@cf/openai/gpt-oss-20b", "@cf/zai-org/glm-4.7-flash")
OR_PREFERENCE = ("gpt-oss-120b", "nemotron", "glm", "qwen", "llama", "gpt-oss-20b")
ATTEST_TEXT = ("I confirm that this account has NO payment method and NO billing enabled, that I will not add either, and that I want TrendRadar to stop using this provider rather than ever incur a charge.")


def grant_text(provider: str) -> str:
    return (f"I, the owner of this TrendRadar workspace, decide that the same derived summaries of my own saved scan that I allowed for Groq (ticker, company name, sector, last price, price change, 52-week range, "
            f"technical scores, ranks and flags, risk metrics, the data provider's summary ratios, sector averages and counts, and the questions and context I type, but never raw price history) may ALSO be "
            f"sent to {SPECS[provider]['label']} when it is used as a free fallback. This is a separate decision for this provider only; it does not resolve the original data provider's terms; "
            f"I can revoke it by deleting this file.")


def grant_path(provider: str, workspace: Path) -> Path:
    return workspace / f"ai-data-grant-{provider}.json"


def grant_body(provider: str) -> dict:
    t = grant_text(provider)
    return {"schema": "TR_OWNER_THIRD_PARTY_AI_SUMMARY_GRANT_V2", "provider": provider, "text": t, "text_sha256": hashlib.sha256(t.encode()).hexdigest()}


def grant_allowed(provider: str, workspace: Path | None) -> bool:
    if provider == "groq":
        return C.ai_data_allowed(workspace)
    if workspace is None or provider not in SPECS or not SPECS[provider]["auto"]:
        return False
    gp = grant_path(provider, workspace)
    try:
        if gp.is_symlink():
            return False
        rec = json.loads(gp.read_text())
    except (OSError, ValueError):
        return False
    t = grant_text(provider)
    return isinstance(rec, dict) and rec.get("provider") == provider and rec.get("text") == t and rec.get("text_sha256") == hashlib.sha256(t.encode()).hexdigest()


# ---------------------------------------------------------------- per-provider secrets
def env_path(provider: str, base: Path) -> Path:
    return base / C.SECRET_DIR / f"{provider}.env"


def load_env(provider: str, base: Path) -> dict | None:
    path = env_path(provider, base)
    if not path.exists() and not path.is_symlink():
        return None
    C._check_private(path.parent, True)
    C._check_private(path, False)
    try:
        text = path.read_text()
    except (OSError, UnicodeDecodeError) as exc:
        raise C.ConfigError(f"{path.name} could not be read") from exc
    out = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        k, sep, v = line.partition("=")
        if not sep or k.strip() not in ALLOWED_KEYS.get(provider, ()):
            raise C.ConfigError(f"unrecognised line in {path.name}")
        out[k.strip()] = v.strip().strip("\"'")
    return out


ALLOWED_KEYS = {"cloudflare": ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_MODEL", "CLOUDFLARE_ENABLED", "CLOUDFLARE_FREE_ATTESTED", "CLOUDFLARE_ATTESTED_AT", "CLOUDFLARE_KEY_SHA"),
                "openrouter": ("OPENROUTER_API_KEY", "OPENROUTER_MODEL", "OPENROUTER_ENABLED", "OPENROUTER_FREE_ATTESTED", "OPENROUTER_ATTESTED_AT", "OPENROUTER_KEY_SHA")}
ATTESTATION_MAX_AGE = timedelta(days=90)                                           # the no-billing statement is renewed regularly: accounts change


def key_sha(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def attestation_valid(env: dict, provider: str, key: str, now: datetime | None = None) -> tuple[bool, str]:
    P_ = provider.upper()
    if env.get(f"{P_}_FREE_ATTESTED", "false").lower() != "true":
        return False, "the no-billing attestation has not been given"
    if env.get(f"{P_}_KEY_SHA") != key_sha(key):
        return False, "the attestation was made for a different key"
    try:
        at = datetime.fromisoformat(env.get(f"{P_}_ATTESTED_AT", ""))
    except ValueError:
        return False, "the attestation has no valid date"
    if (now or datetime.now(timezone.utc)) - at > ATTESTATION_MAX_AGE:
        return False, "the attestation is older than 90 days: confirm again with ./trendradar ai setup"
    return True, "attested"


def write_env(provider: str, base: Path, key: str, *, account: str | None = None, model: str | None = None, attested: bool = False) -> Path:
    if provider not in ALLOWED_KEYS:
        raise C.ConfigError("unknown provider")
    if not KEY_SHAPES[provider].fullmatch(key):
        raise C.ConfigError("that does not look like a key for this provider")
    if provider == "cloudflare" and not (account and ACCOUNT_SHAPE.fullmatch(account)):
        raise C.ConfigError("the Cloudflare account id is 32 lowercase hex characters")
    if model is not None and not MODEL_SHAPE.fullmatch(model):
        raise C.ConfigError("that is not a valid model id")
    P = provider.upper()
    lines = [f"{'CLOUDFLARE_API_TOKEN' if provider == 'cloudflare' else 'OPENROUTER_API_KEY'}={key}", f"{P}_ENABLED=true", f"{P}_FREE_ATTESTED={'true' if attested else 'false'}",
             f"{P}_KEY_SHA={key_sha(key)}", f"{P}_ATTESTED_AT={datetime.now(timezone.utc).isoformat()}"]
    if provider == "cloudflare":
        lines.append(f"CLOUDFLARE_ACCOUNT_ID={account}")
    if model:
        lines.append(f"{P}_MODEL={model}")
    d = base / C.SECRET_DIR
    if d.is_symlink() or (d.exists() and not d.is_dir()):
        raise C.ConfigError("the secrets folder is a symlink or not a folder")
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    p = env_path(provider, base)
    if p.is_symlink():
        raise C.ConfigError("the key file is a symlink")
    tmp = d / f".{provider}.env.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, p)
    finally:
        if tmp.exists():
            tmp.unlink()
    return p


# ---------------------------------------------------------------- runtimes
@dataclass
class Runtime:
    provider: str
    label: str
    client: G.GroqClient
    model_pref: str | None
    max_tool_rounds: int
    max_tools_per_turn: int
    key_id: str
    grant_ok: Callable[[], bool]
    choose: Callable[[G.GroqClient], dict]
    extras: dict = field(default_factory=dict, repr=False)                  # may hold an account id: never part of a repr or a log


class NotReady(Exception):
    def __init__(self, state: str, reason: str):
        super().__init__(reason)
        self.state, self.reason = state, reason


def _ctx(v) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 10**9 else 0


def _pick(free_models: dict[str, dict], preference: tuple[str, ...], configured: str | None) -> dict:
    if configured:
        if configured in free_models:
            return {"model": configured, "llama": "llama" in configured.lower(), "reason": "the configured model is verified free"}
        return {"model": None, "llama": False, "reason": f"the configured model {configured} is not verified free for this account"}
    for pref in preference:
        for mid in sorted(free_models, key=lambda m: -_ctx(free_models[m].get("context_length"))):
            if pref in mid.lower():
                return {"model": mid, "llama": "llama" in mid.lower(), "reason": "best verified-free model in the preference order"}
    return {"model": None, "llama": False, "reason": "no verified-free tool-capable model is available"}


def build_runtime(provider: str, base: Path, workspace: Path | None, ledger: U.Ledger, *, transport=None, sleep=None) -> Runtime:
    """A Runtime for an AUTOMATIC provider, or NotReady(state, reason). Nothing is sent here."""
    spec = SPECS.get(provider)
    if spec is None or not spec["auto"]:
        raise NotReady("EVALUATION_ONLY", spec["order_note"] if spec else "unknown provider")
    kw = {} if sleep is None else {"sleep": sleep}
    lim = U.LIMITS[provider]
    if provider == "groq":
        cfg = C.load_config(base)
        if cfg is None or not cfg.enabled:
            raise NotReady("NOT_CONFIGURED", "no Groq key is stored")
        if not grant_allowed("groq", workspace):
            raise NotReady("GRANT_MISSING", "the Groq data grant has not been recorded")
        ok, why = ledger.can_send("groq")
        if not ok:
            raise NotReady("QUOTA_LOW", why)
        client = G.GroqClient(cfg.api_key, window=G.SHARED_WINDOW, transport=transport, model_guard=Z.guard_for("groq"), **kw)
        return Runtime("groq", "Groq", client, cfg.model, cfg.max_tool_rounds, cfg.max_tools_per_turn, hashlib.sha256(cfg.api_key.encode()).hexdigest()[:8], lambda: grant_allowed("groq", workspace),
                       lambda c: G.choose_model(c.list_models(), cfg.model))
    env = load_env(provider, base)
    if env is None or env.get(f"{provider.upper()}_ENABLED", "true").lower() != "true":
        raise NotReady("NOT_CONFIGURED", f"no {spec['label']} key is stored")
    key_for_attest = env.get("OPENROUTER_API_KEY" if provider == "openrouter" else "CLOUDFLARE_API_TOKEN", "")
    ok_att, why_att = attestation_valid(env, provider, key_for_attest)
    if not ok_att:
        raise NotReady("NOT_ATTESTED", why_att)
    if not grant_allowed(provider, workspace):
        raise NotReady("GRANT_MISSING", f"the {spec['label']} data grant has not been recorded")
    ok, why = ledger.can_send(provider)
    if not ok:
        raise NotReady("QUOTA_LOW", why)
    configured = env.get(f"{provider.upper()}_MODEL") or None
    window = G._Window()
    if provider == "openrouter":
        key = env.get("OPENROUTER_API_KEY", "")
        free: dict[str, dict] = {}
        guard = Z.guard_for("openrouter", free_models=free.keys())                       # a live view: the set fills in when the catalogue is read
        client = G.GroqClient(key, base_url=spec["base"], label="OpenRouter", model_guard=guard, transport=transport, rpm=lim["rpm"], tpm=8000, window=window, **kw)

        def or_response_guard(data: dict, requested: str) -> None:                       # tripwire: the answering model must still be a :free variant
            got = data.get("model")
            if isinstance(got, str) and requested.endswith(":free") and not got.endswith(":free"):
                client.tier_suspect = True
                raise Z.ZeroCostBlocked("the provider answered with a model that is not a :free variant")
        client.response_guard = or_response_guard

        def choose(c: G.GroqClient) -> dict:
            free.clear()
            for m in c.list_models_raw():
                if Z.openrouter_free(m)[0]:
                    free[m["id"]] = m
            return _pick(free, OR_PREFERENCE, configured)
        return Runtime("openrouter", "OpenRouter", client, configured, 5, 8, hashlib.sha256(key.encode()).hexdigest()[:8], lambda: grant_allowed("openrouter", workspace), choose, {"free": free})
    key, account = env.get("CLOUDFLARE_API_TOKEN", ""), env.get("CLOUDFLARE_ACCOUNT_ID", "")
    if not ACCOUNT_SHAPE.fullmatch(account):
        raise NotReady("NOT_CONFIGURED", "the Cloudflare account id is missing or malformed")
    base_url = spec["base"].format(account=account)
    guard = Z.guard_for("cloudflare", attested=True)
    client = G.GroqClient(key, base_url=base_url, label="Cloudflare", model_guard=guard, transport=transport, rpm=lim["rpm"], tpm=lim["tpm"], window=window, **kw)

    def choose_cf(c: G.GroqClient) -> dict:
        candidates = [configured] if configured else list(CF_PREFERENCE)
        offered = None
        try:                                                                                   # best effort: the catalogue endpoint is not part of the OpenAI-compatible surface
            res = c.get_json(f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/models/search?task=Text%20Generation&per_page=100")
            offered = {m.get("name") for m in res.get("result", []) if isinstance(m, dict)}
        except G.GroqError:
            offered = None
        for m in candidates:
            if Z.cloudflare_ok(m, True)[0] and (offered is None or m in offered):
                return {"model": m, "llama": "llama" in m.lower(), "reason": "not on Cloudflare's paid-only list" + ("; present in the account catalogue" if offered is not None else "; catalogue not checked")}
        return {"model": None, "llama": False, "reason": "no eligible Cloudflare model (paid-only, deprecated or not offered)"}
    return Runtime("cloudflare", "Cloudflare", client, configured, 5, 8, hashlib.sha256(key.encode()).hexdigest()[:8], lambda: grant_allowed("cloudflare", workspace), choose_cf, {"account": account})


def overview(base: Path | None, workspace: Path | None, ledger: U.Ledger) -> list[dict]:
    """One row per provider for the CLI and the settings area. No network, no secrets."""
    rows = []
    for pid, spec in SPECS.items():
        row = {"provider": pid, "label": spec["label"], "note": spec["order_note"], "automatic": spec["auto"]}
        if base is None:
            row.update(state="NOT_CONFIGURED", reason="no workspace")
        else:
            try:
                build_runtime(pid, base, workspace, ledger).client.close()
                row.update(state="READY", reason="key, grant and today's allowance are in place")
            except NotReady as exc:
                row.update(state=exc.state, reason=exc.reason)
            except C.ConfigError as exc:
                row.update(state="CONFIG_UNSAFE", reason=str(exc))
        row["usage_today"] = {k: v for k, v in ledger.snapshot(pid).items() if k in ("requests", "ok", "failed", "tokens_in", "tokens_out", "neurons_est", "disabled", "recent_success_rate", "limits")}
        rows.append(row)
    return rows


# ---------------------------------------------------------------- news content is a SEPARATE grant per provider
def news_grant_text(provider: str) -> str:
    return (f"I, the owner of this TrendRadar workspace, decide that stored news and corporate-document items that I imported, or that come from feeds I allow-listed after reading their terms, may be sent to "
            f"{SPECS[provider]['label']} when they match a question I ask: the headline, the publisher, the publication date, the matched company and the https link. This is separate from the grant for scan "
            f"summaries. I understand free AI tiers may retain prompts or use them for training, I accept that for this content only, and I can revoke this by deleting this file.")


def news_grant_path(provider: str, workspace: Path) -> Path:
    return workspace / f"ai-news-grant-{provider}.json"


def news_grant_body(provider: str) -> dict:
    t = news_grant_text(provider)
    return {"schema": "TR_OWNER_NEWS_TO_AI_GRANT_V1", "provider": provider, "text": t, "text_sha256": hashlib.sha256(t.encode()).hexdigest()}


def news_grant_allowed(provider: str, workspace: Path | None) -> bool:
    if workspace is None or provider not in SPECS or not SPECS[provider]["auto"]:
        return False
    gp = news_grant_path(provider, workspace)
    try:
        if gp.is_symlink():
            return False
        rec = json.loads(gp.read_text())
    except (OSError, ValueError):
        return False
    t = news_grant_text(provider)
    return isinstance(rec, dict) and rec.get("provider") == provider and rec.get("text") == t and rec.get("text_sha256") == hashlib.sha256(t.encode()).hexdigest()
