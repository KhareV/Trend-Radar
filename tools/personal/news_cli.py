#!/usr/bin/env python3
"""Owner-run news store management. Run through `./trendradar news <action>`.

  status                                     what the store holds (no network)
  import --file F --publisher P [--ticker T] [--url U] [--published ISO] [--kind filing|article|lead] [--title TEXT] [--no-ai]
  feeds add --id ID --url HTTPS_URL [--publisher P] [--kind article|lead|filing] [--no-ai]      allow-list a feed (nothing is fetched)
  feeds list | feeds remove --id ID
  refresh --yes-contact-feeds [--id ID]      fetch every enabled allow-listed feed ONCE (the only network use here)
Nothing here runs by itself. A feed is your decision: check its terms; rights flags decide whether items may be shown to the AI (default for feeds: NOT)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.copilot import news_sources as NS  # noqa: E402


def _rows(home: Path):
    from app.copilot import config as C, tools as T
    from app.ops.config import register_personal_root
    from app.scans import rights as R
    ws = home / "workspaces" / "stocks"
    C.register_home(home)
    register_personal_root(ws)
    R.register_owner_grant(ws / R.GRANT_FILE)
    import stocks_workspace as SWK
    return T.build_view(SWK.open_store(ws)).rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=("status", "import", "feeds", "refresh"))
    ap.add_argument("sub", nargs="?")
    ap.add_argument("--home", type=Path, required=True)
    for f in ("--file", "--publisher", "--ticker", "--url", "--published", "--title", "--id", "--kind"):
        ap.add_argument(f)
    ap.add_argument("--ai-ok-doc", dest="ai_ok_doc", action="store_true")
    ap.add_argument("--ai-ok", action="store_true", help="feeds add: the feed's terms allow its items to be processed by an AI model (default: NOT)")
    ap.add_argument("--yes-contact-feeds", action="store_true")
    a = ap.parse_args()
    store = NS.Store(a.home / "workspaces" / "stocks" / "news-store.json")
    if a.action == "status" or (a.action == "feeds" and a.sub == "list"):
        items = store.items()
        print(json.dumps({"sources": {k: {kk: v for kk, v in s.items()} for k, s in store.sources().items()}, "items": len(items), "clusters": len({i["cluster"] for i in items}),
                          "with_ai_rights": sum(1 for i in items if i.get("rights_ai")), "primary_filings": sum(1 for i in items if i["verification"] == "PRIMARY_FILING")}, indent=1))
        return 0
    if a.action == "import":
        if not (a.file and a.publisher):
            print("--file and --publisher are required", file=sys.stderr)
            return 2
        import stat as _st
        fp = Path(a.file)
        if fp.is_symlink() or not _st.S_ISREG(fp.stat().st_mode):
            print("--file must be a regular file (not a link or device)", file=sys.stderr)
            return 2
        with open(fp, "rb") as fh:
            text = fh.read(NS.MAX_DOC_CHARS * 4).decode("utf-8", errors="replace")[:NS.MAX_DOC_CHARS]
        res = NS.import_document(store, _rows(a.home), text=text, title=a.title or Path(a.file).stem.replace("_", " "), ticker=a.ticker, publisher=a.publisher, url=a.url, published=a.published,
                                 kind=a.kind or "article", rights_ai=bool(a.ai_ok))
        print(json.dumps(res))
        return 0
    if a.action == "feeds" and a.sub == "add":
        if not (a.id and a.url) or not a.url.startswith("https://"):
            print("--id and an https --url are required", file=sys.stderr)
            return 2
        store.set_source(a.id, {"type": "feed", "url": a.url, "publisher": a.publisher or a.id, "kind": a.kind or "lead", "enabled": True, "rights": {"store": True, "display": True, "ai": bool(a.ai_ok)}})
        print(f"Allow-listed {a.id}. Nothing was fetched." + ("" if a.ai_ok else " Its items will NOT be shown to the AI (re-add with --ai-ok only after reading its terms)."))
        return 0
    if a.action == "feeds" and a.sub == "remove":
        store.remove_source(a.id or "")
        print("Removed the feed and its stored items.")
        return 0
    if a.action == "refresh":
        if not a.yes_contact_feeds:
            print("`refresh` fetches every enabled allow-listed feed once. Add --yes-contact-feeds to proceed.")
            return 2
        print(json.dumps(NS.refresh(store, _rows(a.home), only=a.id), indent=1))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
