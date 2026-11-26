#!/usr/bin/env python3
"""Owner-run setup for the Groq research copilot. Run through `./trendradar ai <action>`.

  status                        no network: is a key stored, is the data grant recorded, which model would be chosen offline
  setup [--model ID]            type your Groq key into a HIDDEN prompt (never on the command line, never echoed); stored in <home>/secrets/groq.env (0600)
  allow-data --confirm          record YOUR decision to let derived summaries of your scan be sent to Groq (prints the exact statement first)
  revoke [--remove-key]         delete that decision (and optionally the stored key); effective immediately
  test --yes-contact-groq       ONE bounded live check: list the models your account offers, pick one, answer one question using the real data tools; prints usage

Nothing here is run by the application on its own, and nothing stores or prints the key."""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.copilot import answer, config as C, groq_client as G, providers as P, usage as U, zero_cost as Z  # noqa: E402


def workspace(home: Path) -> Path:
    return home / "workspaces" / "stocks"


def _providers(home: Path, ws: Path) -> int:
    """Eligibility and today's usage for every provider. No network, no secrets."""
    C.register_home(home)
    rows = P.overview(home, ws, answer.ledger_for(ws))
    for r in rows:
        u = r["usage_today"]
        extra = f"  today: {u['requests']} requests, {u['tokens_in'] + u['tokens_out']} tokens" + (f", ~{u['neurons_est']:.0f} Neurons (estimate)" if r["provider"] == "cloudflare" else "")
        print(f"{r['provider']:13} {r['state']:15} {r['reason']}\n{'':13} {r['note']}{extra}")
    print("\nZero cost: only providers with a key, their OWN data grant, a no-billing attestation (Cloudflare, OpenRouter) and a model verified free are ever used. NVIDIA Build is evaluation-only.")
    return 0


def _write_private(path: Path, text: str) -> None:
    """Atomic, 0600, never through a symlink (the readers refuse links, so the writer must not create one by following)."""
    if path.is_symlink():
        raise SystemExit(f"{path} is a symlink; refusing to write through it")
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _hidden(prompt: str) -> str:
    return getpass.getpass(prompt).strip()


def _provider_action(a, home: Path, ws: Path) -> int:
    from getpass import getpass  # noqa: F401
    prov = a.provider
    if a.action == "setup":
        if not sys.stdin.isatty():
            print("setup needs an interactive terminal (the key is typed into a hidden prompt).", file=sys.stderr)
            return 2
        print(P.ATTEST_TEXT + "\n")
        if input("Type I CONFIRM to attest, anything else to stop: ").strip() != "I CONFIRM":
            print("Not stored: the no-billing attestation is required (this provider is never used without it).")
            return 1
        account = input("Cloudflare account id (32 hex characters): ").strip() if prov == "cloudflare" else None
        key = _hidden(f"{prov} API {'token' if prov == 'cloudflare' else 'key'} (input hidden): ")
        try:
            p = P.write_env(prov, home, key, account=account, model=a.model, attested=True)
        except C.ConfigError as exc:
            print(f"Not stored: {exc}", file=sys.stderr)
            return 1
        print(f"Stored in {p} (readable only by you). Next: ./trendradar ai allow-data --provider {prov} --confirm   then   ./trendradar ai test --provider {prov} --yes-contact")
        return 0
    if a.action == "allow-data":
        print("This records the following decision in your workspace:\n\n  " + P.grant_text(prov) + "\n")
        if not a.confirm:
            print("Nothing was recorded. To record it, run again with --confirm.")
            return 2
        p = P.grant_path(prov, ws)
        ws.mkdir(parents=True, exist_ok=True)
        _write_private(p, json.dumps(P.grant_body(prov), indent=1))
        print(f"Recorded in {p}. Remove it any time with ./trendradar ai revoke --provider {prov}.")
        return 0
    if a.action == "revoke":
        P.grant_path(prov, ws).unlink(missing_ok=True)
        if a.remove_key:
            P.env_path(prov, home).unlink(missing_ok=True)
        print("Revoked." + (" The stored key was removed." if a.remove_key else ""))
        return 0
    if a.action == "test":
        if not (a.yes_contact or a.yes_contact_groq):
            print(f"`test` contacts the provider's API (a models listing and a few small chat requests). Add --yes-contact to proceed.")
            return 2
        return _live_provider_test(home, ws, prov)
    print("status: use ./trendradar ai providers")
    return 0


def _live_provider_test(home: Path, ws: Path, prov: str) -> int:
    C.register_home(home)
    from app.ops.config import register_personal_root
    from app.scans import rights as R
    register_personal_root(ws)
    R.register_owner_grant(ws / R.GRANT_FILE)
    import stocks_workspace as SWK
    store = SWK.open_store(ws)
    ledger = answer.ledger_for(ws)
    rc = 0
    for pid in (["groq", "cloudflare", "openrouter"] if prov == "all-free" else [prov]):
        print(f"\n=== {pid}")
        try:
            rt = P.build_runtime(pid, home, ws, ledger)
        except P.NotReady as exc:
            print(json.dumps({"provider": pid, "state": exc.state, "reason": exc.reason}))
            rc = rc or 1
            continue
        try:
            choice = rt.choose(rt.client)
            print(json.dumps({"provider": pid, "chosen": choice}, indent=1))
            if choice["model"] is None:
                rc = 1
                continue
            out = answer._guarded_turn(rt, "How fresh is my saved scan, how many stocks are scored, and is any forecast available?", None, "explain", store, home, ws)
            c = rt.client
            ledger.record(pid, attempts=c.http_attempts, ok=out["status"] == "OK", tokens_in=c.input_tokens, tokens_out=c.output_tokens, model=out.get("model") or "", error=None if out["status"] == "OK" else out["status"])
            print(json.dumps({k: out[k] for k in ("status", "message", "model", "findings", "tools_used", "usage") if k in out}, indent=1, default=str)[:1800])
            rc = rc or (0 if out["status"] == "OK" else 1)
        except G.GroqError as exc:
            print(json.dumps({"provider": pid, "status": exc.code, "problem": str(exc)[:200]}))
            rc = 1
        finally:
            rt.client.close()
    return rc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=("status", "setup", "allow-data", "allow-news", "revoke", "test", "providers"))
    ap.add_argument("--provider", default=None, choices=("groq", "cloudflare", "openrouter", "all-free"))
    ap.add_argument("--yes-contact", action="store_true", help="test: you accept that this contacts the provider's API")
    ap.add_argument("--home", type=Path, required=True)
    ap.add_argument("--model")
    ap.add_argument("--confirm", action="store_true")
    ap.add_argument("--remove-key", action="store_true")
    ap.add_argument("--yes-contact-groq", action="store_true")
    a = ap.parse_args()
    home = a.home.resolve()
    ws = workspace(home)
    if a.action == "providers":
        return _providers(home, ws)
    if a.provider == "all-free" and a.action != "test":
        print("--provider all-free is only for `test`; name one provider for setup, allow-data, allow-news and revoke.", file=sys.stderr)
        return 2
    if a.action == "allow-news":
        prov = a.provider or "groq"
        print("This records the following decision in your workspace:\n\n  " + P.news_grant_text(prov) + "\n")
        if not a.confirm:
            print("Nothing was recorded. To record it, run again with --confirm.")
            return 2
        ws.mkdir(parents=True, exist_ok=True)
        _write_private(P.news_grant_path(prov, ws), json.dumps(P.news_grant_body(prov), indent=1))
        print(f"Recorded. Remove it any time by deleting {P.news_grant_path(prov, ws).name}.")
        return 0
    if a.provider in ("cloudflare", "openrouter") or (a.provider == "all-free" and a.action == "test"):
        return _provider_action(a, home, ws)
    if a.action == "status":
        st = answer.status(home, ws)
        print(json.dumps({**st, "key_file": str(C.secret_path(home)), "data_grant": C.ai_data_allowed(ws), "news_source": "none connected (see docs/AI_COPILOT.md)"}, indent=1))
        return 0
    if a.action == "setup":
        if not sys.stdin.isatty():
            print("setup needs an interactive terminal (the key is typed into a hidden prompt).", file=sys.stderr)
            return 2
        key = getpass.getpass("Groq API key (input hidden; it is not shown or stored anywhere else): ").strip()
        try:
            p = C.write_key_file(home, key, a.model)
        except C.ConfigError as exc:
            print(f"Not stored: {exc}", file=sys.stderr)
            return 1
        print(f"Stored in {p} (readable only by you). Next: ./trendradar ai allow-data --confirm   then   ./trendradar ai test --yes-contact-groq")
        return 0
    if a.action == "allow-data":
        print("This records the following decision in your workspace:\n\n  " + C.AI_GRANT_TEXT + "\n")
        if not a.confirm:
            print("Nothing was recorded. To record it, run again with --confirm.")
            return 2
        p = C.ai_grant_path(ws)
        ws.mkdir(parents=True, exist_ok=True)
        _write_private(p, json.dumps(C.ai_grant_body(), indent=1))
        print(f"Recorded in {p}. Remove it any time with ./trendradar ai revoke.")
        return 0
    if a.action == "revoke":
        C.ai_grant_path(ws).unlink(missing_ok=True)
        if a.remove_key:
            C.secret_path(home).unlink(missing_ok=True)
        print("Revoked." + (" The stored key was removed." if a.remove_key else ""))
        return 0
    if not a.yes_contact_groq:
        print("`test` contacts api.groq.com (list models, then a few small chat requests to answer one question). Add --yes-contact-groq to proceed.")
        return 2
    C.register_home(home)
    try:
        return _live_test(home, ws, a)
    except G.GroqAuthError:
        print(json.dumps({"status": "AI_KEY_REJECTED", "problem": "Groq rejected the stored key", "note": "run ./trendradar ai setup to store a new key (your data grant is unchanged)"}, indent=1))
        return 1
    except G.GroqError as exc:                                         # a provider or connectivity problem is reported plainly, with the stable code, never as a traceback
        print(json.dumps({"status": exc.code, "problem": str(exc)[:200], "note": "this is the provider/connection, not your stored key or grant (those are unchanged)"}, indent=1))
        return 1
    except Exception as exc:                                           # noqa: BLE001 - anything else: the type only (never the text, which could echo a response), no traceback
        print(json.dumps({"status": "AI_PROVIDER_ERROR", "problem": f"unexpected {type(exc).__name__}", "note": "no key or grant was changed"}, indent=1))
        return 1


def _live_test(home: Path, ws: Path, a) -> int:
    st = answer.status(home, ws)
    if st["state"] != "READY":
        print(json.dumps(st, indent=1))
        return 1
    from app.ops.config import register_personal_root
    from app.scans import rights as R
    register_personal_root(ws)
    R.register_owner_grant(ws / R.GRANT_FILE)
    import stocks_workspace as SWK
    store = SWK.open_store(ws)
    cfg = C.load_config(home)
    client = G.GroqClient(cfg.api_key, model_guard=Z.guard_for("groq"))
    try:
        models = client.list_models()
        choice = G.choose_model(models, cfg.model)
        print(json.dumps({"models_offered": models, "chosen": choice}, indent=1))
        if choice["model"] is None:
            return 1
        out = answer.ask("How fresh is my saved scan, how many stocks are scored, and is any forecast available?", None, "explain", store=store, client=client, cfg=cfg, base=home, workspace=ws)
        print(json.dumps({k: out[k] for k in ("status", "message", "model", "summary", "findings", "interpretation", "gaps", "data_as_of", "tools_used", "usage") if k in out}, indent=1, default=str))
        return 0 if out["status"] == "OK" else 1
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
