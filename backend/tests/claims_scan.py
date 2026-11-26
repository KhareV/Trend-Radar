"""Claim-like wording inventory for user-readable text (frontend TS/TSX and the backend strings the legacy UI shows, including the API's `entry_signal`). It INVENTORIES;
it does not clear, and it is a LOWER BOUND: the lexicon is a list of phrasings, not a classifier, and many marketing phrasings are not in it.

Negation counts only when a negation word is IMMEDIATELY before the claim (optionally followed by one filler word such as "a", "an", "any", "of" or "claim of"), and
"not only", "no doubt", "no hidden" and "no fees" never negate (they introduce a claim). A window-based rule once let "Not only is this a guaranteed winner" through."""
import json
import re
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LEXICON = [r"\b(?:tend|tends|tended)\s+to\b", r"\balmost\s+always\b", r"\boutperform\w*", r"\bpredict\w*", r"\bforecast\w*", r"\bexpected\s+return", r"\bbullish\b", r"\bbearish\b",
           r"\b(?:upward|downward)\s+bias\b", r"\bpotential\s+(?:bounce|reversal|breakout)\b", r"\bwatch\s+for\s+(?:a\s+)?reversal", r"\bentry\s+signal", r"\b(?:buy|sell)\s+signals?\b",
           r"\bsuggested\s+stop", r"\bstop[- ]loss", r"\bprice\s+target", r"\bwinners?\b", r"\btop\s+\d+\s*%", r"\bguarantee[ds]?\b", r"\bwill\s+(?:rise|beat|gain|go\s+up|outperform|rally)\b",
           r"\bbeats?\s+the\s+market\b", r"\bproven\b", r"\bstrong\s+(?:buy|sell)\b", r"\bfound\s+they\s+all\b", r"\bgenerally\s+bullish\b", r"\bmore\s+reliable\b",
           r"\bsignal\s+accumulation\b", r"\breal\s+upward\s+momentum\b", r"\balpha\b",
           r"\bbuy\s+above\b", r"\bdo\s+not\s+enter\b", r"\bavoid\s+chasing\b", r"\btypically\s+avoid\b", r"\bsetup\s+forming\b", r"\bextended\b(?=\W*(?:stock|above|beyond|from))",
           # added after the final quantitative review (real shipped wording in _entry_signal, and plausible phrasings that were neither flagged nor inventoried)
           r"\bwait\s+for\s+(?:a\s+)?(?:new\s+base|pullback|low|breakout|pivot|confirmation)", r"\bwatch\s+for\s+(?:a\s+)?volume", r"\bchasing\b", r"\bmost\s+\w+\s+\w*\s*come\s+from\b",
           r"\bleads?\s+to\s+higher\b", r"\bhigher\s+(?:score|rank)s?\s+(?:means|mean|lead|predict)", r"\bhistorically\b", r"\bwill\s+(?:soar|climb|surge|increase|continue|keep)\b",
           r"\bout-?perform\w*", r"\bbeat\s+the\s+(?:index|benchmark)\b", r"\bbuy\s+rating\b", r"\btime\s+to\s+buy\b", r"\baccumulate\b", r"\bbuy\s+the\s+dip\b",
           r"\btake\s+profits?\b", r"\bstoploss\b", r"\btarget\s+price\b", r"\brisk-?free\b", r"\b(?:backtested|projected)\s+returns?\b", r"\b(?:top|best)\s+performers?\b",
           r"\bpoised\s+to\b", r"\blikely\s+to\s+(?:rise|gain|rally)\b", r"\bshould\s+rise\b"]
RX = re.compile("|".join(LEXICON), re.I)
NEG_TAIL = re.compile(r"(?:^|[^A-Za-z'])(?:not|no|never|nor|neither|without|cannot|nothing|isn't|doesn't|don't|isnt|doesnt|dont|[a-z]+n't)\W+(?:(?:a|an|the|any|of|claim\s+of|guarantee\s+of|just\s+a)\W+)?$", re.I)
NOT_NEGATING = re.compile(r"\b(?:not\s+only|no\s+doubt|no\s+hidden|no\s+fees?|no\s+risk)\b", re.I)
BOUNDARY = re.compile(r"[.!?;<>{}\"`\n]")
SCOPES = (("frontend/app", (".tsx", ".ts")), ("frontend/components", (".tsx", ".ts")), ("frontend/lib", (".tsx", ".ts")), ("backend/app/signals", (".py",)), ("backend/app/screening", (".py",)), ("backend/app/api", (".py",)),
          ("backend/app/scanner.py", (".py",)))


def negated(text: str, start: int) -> bool:
    sentence_start = max((b.end() for b in BOUNDARY.finditer(text[:start])), default=0)
    window = text[max(sentence_start, start - 60):start]
    if NOT_NEGATING.search(window):
        return False
    return bool(NEG_TAIL.search(window))


def hits(text: str):
    text = text.replace("&apos;", "'").replace("&#39;", "'").replace("&rsquo;", "'").replace("’", "'")      # JSX entities contain ';', which is a sentence boundary
    return [(m.group(0).lower(), text.count("\n", 0, m.start()) + 1) for m in RX.finditer(text) if not negated(text, m.start())]


def files():
    for base, exts in SCOPES:
        p = REPO / base
        for f in ([p] if p.is_file() else sorted(x for x in p.rglob("*") if x.suffix in exts and "node_modules" not in x.parts)):
            if "harness" in f.name.lower() or "/tests/" in str(f):
                continue
            yield f


def inventory() -> dict[str, int]:
    out = Counter()
    for f in files():
        for phrase, _ in hits(f.read_text(errors="ignore")):
            key = re.sub(r"\s+", " ", phrase)                       # whitespace (including a line break inside a phrase) is normalised so a reformat cannot fail the ratchet
            out[f"{f.relative_to(REPO)}::{key}"] += 1
    return dict(sorted(out.items()))


if __name__ == "__main__":
    inv = inventory()
    if "--write" in sys.argv:
        (REPO / "backend/tests/data/claims_inventory_p21.json").write_text(json.dumps(inv, indent=1, sort_keys=True) + "\n")
    print(len(inv), "distinct file::phrase entries;", sum(inv.values()), "occurrences")
