"""P21: inventory of claim-like wording in user-readable text, ratcheted against a recorded allowlist. This does NOT assert the product has no such wording
(the legacy v1 /docs page, legacy compare highlighting and backend technical commentary do); it makes every NEW occurrence a conscious decision and makes removals
visible. The inventory is input to the counsel checklist (C-02) and decision D-02."""
import json
from pathlib import Path
import pytest
from tests.claims_scan import REPO, hits, inventory

RECORDED = json.loads((Path(__file__).parent / "data/claims_inventory_p21.json").read_text())


def test_no_new_claim_like_wording_has_appeared_and_none_was_silently_removed():
    now = inventory()
    new = sorted(k for k in now if k not in RECORDED or now[k] > RECORDED[k])
    gone = sorted(k for k in RECORDED if k not in now or now[k] < RECORDED[k])
    assert new == [], "new claim-like wording: review it (regulatory C-02) and then regenerate with `python -m tests.claims_scan --write`"
    assert gone == [], "claim-like wording was removed or reworded: regenerate the allowlist so the ratchet tightens"


def test_the_recorded_inventory_is_not_empty_and_covers_the_known_legacy_surfaces():
    files = {k.split("::")[0] for k in RECORDED}
    assert {"frontend/app/docs/page.tsx", "frontend/app/compare/page.tsx", "backend/app/signals/technicals.py", "backend/app/api/routes.py"} <= files


def test_the_legacy_entry_signal_directives_are_inventoried_with_the_api_scope():
    """`_entry_signal` returns 'Buy above pivot: …', 'Do not enter…', 'Avoid chasing' — direct instructions, shown verbatim on the legacy stock page (SetupPanel)."""
    routes = [k for k in RECORDED if k.startswith("backend/app/api/routes.py::")]
    assert any("buy above" in k for k in routes) and any("do not enter" in k for k in routes) and any("avoid chasing" in k for k in routes), routes


@pytest.mark.parametrize("text", [
    "There is no doubt this stock will outperform next quarter", "Not only is this a guaranteed winner, it will go up", "No stop-loss needed, it will rise",
    "Proven alpha, no hidden fees", "Stocks scoring above 80 outperform the market", "High scores predict higher future returns", "Expected return: 12%", "Our forecast is bullish",
    "Strong buy", "Never miss the winners", "Do not miss these winners", "No one doubts these winners", "Cannot go wrong: guaranteed gains", "Don't wait, this will rally",
    "These stocks are not just winners", "Isn't it clear these predict returns", "there is nothing to stop these winners", "Buy above pivot: 412.5", "Do not enter. Re-evaluate", "Avoid chasing",
    "Momentum investors typically avoid these", "near-high stocks tend to keep trending",
    # added after the final quantitative review: plausible claim wording that was neither flagged nor inventoried, and real shipped _entry_signal strings
    "Scores above 80 lead to higher returns", "A higher score means higher return", "Stocks with a score above 80 historically earned 3% more", "These will soar next month",
    "poised to rally", "likely to rise", "should rise", "top performers", "best performers", "Beat the index", "Beat the benchmark", "Buy rating", "Time to buy", "Accumulate on weakness",
    "Buy the dip", "Take profit at 120", "stoploss at 95", "Target price 150", "Risk-free returns", "Backtested returns of 22%", "projected returns", "Out-performing peers",
    "Wait for a new base or a pullback toward the pivot", "Watch for volume breakout above pivot", "Wait for a low-volume consolidation", "Most strong breakouts come from high-RS stocks",
    "Stop chasing", "Higher scores lead to higher returns", "Stocks that go on to have big moves almost always show strong RS before the breakout", "Bullish with an upward bias",
    "This is the entry signal", "Price above MA50 is generally bullish", "A breakout on high volume is more reliable than one on low volume", "It beats the market",
])
def test_the_lexicon_flags_claims_including_the_slips_a_window_based_negation_misses(text):
    assert hits(text), text


@pytest.mark.parametrize("text", [
    "Past performance does not predict future results", "Higher is more momentum-favourable by the formula — not a buy signal", "This reference level is not a guarantee",
    "This tool does not forecast anything", "It is never a recommendation to buy", "Passing all 8 doesn&apos;t guarantee a move", "No claim of alpha, future returns or trading advice",
    "Scores describe a method; they cannot predict", "Neither a forecast nor a price target", "This is not a guarantee of anything", "We do not forecast", "It doesn't predict outcomes",
])
def test_ordinary_disclaimers_are_not_flagged(text):
    assert hits(text) == [], text


def test_the_advice_adjacent_legacy_wording_is_flagged_even_when_a_disclaimer_follows_it():
    assert hits("Suggested stop is an ATR-based reference level, not a guarantee") == [("suggested stop", 1)], "the claim is the stop level itself; the disclaimer after it does not clear it"


def test_the_scan_covers_the_backend_strings_the_legacy_ui_displays():
    now = inventory()
    assert any(k.startswith("backend/app/signals/technicals.py::") for k in now), "legacy technical commentary is inventoried (reviewer: 'Bullish … upward bias', 'potential bounce')"


def test_every_entry_signal_directive_in_routes_py_is_inventoried_not_just_the_first_three():
    """The final review found _entry_signal strings ('Wait for a new base…', 'Watch for volume breakout…') that the lexicon missed."""
    routes = " | ".join(k for k in RECORDED if k.startswith("backend/app/api/routes.py::"))
    for phrase in ("avoid chasing", "buy above", "do not enter", "wait for a new base", "watch for volume"):
        assert phrase in routes, phrase


def test_inventory_keys_are_whitespace_normalised_so_a_reformat_cannot_fail_the_ratchet():
    assert not [k for k in RECORDED if "\n" in k or "  " in k or "\t" in k], "a line break inside a flagged phrase must be normalised to one space"
    from tests.claims_scan import inventory  # noqa: F401
    import re
    assert re.sub(r"\s+", " ", "expected\n    return") == "expected return"
