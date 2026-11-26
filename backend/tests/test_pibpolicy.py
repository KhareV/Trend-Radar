"""domestic policy events from PIB publications: exact extraction (stamp, meeting number, signed change in basis points, level), a missing stance stays missing, availability is the publication stamp (never the earlier central-bank announcement), and a document stamped after the open reacts on the next session."""
from __future__ import annotations

from pathlib import Path

import pytest

from app.forecast import pibpolicy as PP

APR = "<html><body>Ministry of Finance 09 APR 2025 6:14PM by PIB Delhi <h1>RBI Issues April 2025 Policy Update</h1> The Monetary Policy Committee (MPC), in its 54th meeting and the first of the financial year 2025-26, unanimously decided to reduce the policy repo rate by 25 basis points, bringing it down to 6 per cent with immediate effect.</body></html>"
JUN = "<div>Posted On: 06 JUN 2025 4:48PM RBI has announced its latest Monetary Policy today, following the 55 th meeting of its Monetary Policy Committee. Policy repo rate is being reduced by 50 basis points (bps) to 5.50 per cent with immediate effect.</div>"
HIKE = "<p>Posted On: 04 MAY 2022 2:30PM The 5th meeting: the policy repo rate is being increased by 40 basis points to 4.40 per cent. The stance remains accommodative.</p>"


def test_both_source_check_wordings_parse_exactly():
    a, j = PP.parse(APR), PP.parse(JUN)
    assert (a["published_ist"], a["meeting_number"], a["change_bp"], a["repo_rate_after_percent"]) == ("2025-04-09 18:14", 54, -25, 6.0)
    assert (j["published_ist"], j["meeting_number"], j["change_bp"], j["repo_rate_after_percent"]) == ("2025-06-06 16:48", 55, -50, 5.5)


def test_a_hike_has_a_positive_sign_and_a_stated_stance_is_read_while_an_unstated_one_stays_missing():
    h = PP.parse(HIKE)
    assert h["change_bp"] == 40 and h["repo_rate_after_percent"] == 4.4 and h["stance"] == "accommodative"
    assert PP.parse(APR)["stance"] is None and "STANCE_NOT_STATED_IN_DOCUMENT" in PP.parse(APR)["flags"]


def test_a_document_without_an_exact_change_or_a_stamp_is_flagged_not_guessed():
    d = PP.parse("<p>The committee reviewed the outlook and kept the rate unchanged.</p>")
    assert d["change_bp"] is None and d["published_ist"] is None and {"NO_EXACT_RATE_CHANGE", "NO_PUBLICATION_STAMP"} <= set(d["flags"])


def test_reacting_session_skips_holidays_and_follows_the_stamp_not_the_announcement():
    dates = ("2025-04-08", "2025-04-09", "2025-04-11", "2025-04-15")          # 10 April is not a session (exchange holiday)
    assert PP.first_reacting_session("2025-04-09 18:14", dates) == 2                # after the 09 April open: next session is the 11th
    assert PP.first_reacting_session("2025-04-09 08:00", dates) == 1                # before the open of the 9th
    assert PP.first_reacting_session("2025-04-20 10:00", dates) is None             # beyond the data


def test_the_real_stored_documents_give_the_two_checked_values():
    from pathlib import Path as P
    d = P.home() / "Library/Application Support/TrendRadar/private-data/research/news/pib"
    if not (d / "2120509.html").exists():
        pytest.skip("the stored source documents are private data on the owner's machine")
    assert PP.parse((d / "2120509.html").read_bytes())["published_ist"] == "2025-04-09 18:14"
    assert PP.parse((d / "154573.html").read_bytes())["change_bp"] == -50
