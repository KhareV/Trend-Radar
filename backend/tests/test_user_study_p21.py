"""P21: human validation can only be NOT_RUN / DIAGNOSTIC_ONLY / COMPLETED_SMALL_SAMPLE from consented, registered, valid, unique human rows; simulated users never count.
Limit (documented in the tool): a spreadsheet cannot prove a row came from a real person; independent audit of raw session records is required for the gate."""
import csv
import importlib.util
import json
from pathlib import Path
import pytest

REPO = Path(__file__).resolve().parents[2]
HEADER = next(csv.reader((REPO / "docs/user-study/recording-sheet.csv").open()))
REG_HEADER = next(csv.reader((REPO / "docs/user-study/consent-register.csv").open()))


def tool():
    spec = importlib.util.spec_from_file_location("study", REPO / "tools/p21_study_analyze.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def write(path, header, rows):
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, header); w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in header})
    return path


def row(pid="P01", **kw):
    base = dict(participant_id=pid, participant_type="HUMAN", consent_id=f"C-{pid}", session_id=f"S-{pid}", role="NOVICE", input_method="KEYBOARD", task_id="T1", outcome="UNAIDED", seconds="40", errors="0",
                nav_failures="0", missingness="CORRECT", provenance="CORRECT", uncertainty="PARTIAL", synthetic_vs_real="CORRECT", confidence_1_7="5")
    base.update(kw)
    return base


def register(tmp_path, pids, **over):
    base = dict(moderator_id="M-1", date_consent_recorded="2026-12-01", quotes_ok="YES", recording_ok="NO"); base.update(over)
    return write(tmp_path / "register.csv", REG_HEADER, [dict(participant_id=p, consent_id=f"C-{p}", session_id=f"S-{p}", **base) for p in pids])


def analyse(tmp_path, rows, pids=None, **reg_over):
    pids = pids if pids is not None else sorted({r["participant_id"] for r in rows})
    return tool().analyse(write(tmp_path / "s.csv", HEADER, rows), register(tmp_path, pids, **reg_over))


def test_the_checked_in_recording_sheet_and_register_are_empty_so_validation_is_not_run():
    r = tool().analyse(REPO / "docs/user-study/recording-sheet.csv")
    assert r["human_user_validation"] == "NOT_RUN" and r["eligible_participants"] == 0 and r["baseline"] == "NONE_RECORDED" and r["consent_register_entries"] == 0
    assert "INDEPENDENT_REVIEW_OF_RAW_SESSION_RECORDS" in r["verification_required"]


@pytest.mark.parametrize("kind", ["PERSONA", "AUTOMATED", "SIMULATED", "AI", "playwright", "", "HUMANOID"])
def test_simulated_or_untyped_participants_are_rejected_not_counted(tmp_path, kind):
    r = analyse(tmp_path, [row(f"P{i:02d}", participant_type=kind) for i in range(1, 9)])
    assert r["human_user_validation"] == "NOT_RUN" and r["eligible_rows"] == 0 and sum(r["rejected_rows"].values()) == 8


def test_a_row_typed_human_with_a_made_up_consent_id_is_rejected_unless_the_register_has_it(tmp_path):
    rows = [row("P01", consent_id="C1")]                                                                  # the reviewer's LLM-style row: HUMAN + any consent string
    r = tool().analyse(write(tmp_path / "s.csv", HEADER, rows), register(tmp_path, []))
    assert r["eligible_participants"] == 0 and r["rejected_rows"] == {"NO_MATCHING_CONSENT_REGISTER_ENTRY": 1}
    r = analyse(tmp_path, [row("P01", consent_id="C-OTHER")], ["P01"])
    assert r["eligible_participants"] == 0, "the consent id must match the register entry of THAT participant"


def test_the_register_entry_needs_a_session_and_a_moderator_and_the_sheet_must_cite_the_same_session(tmp_path):
    assert analyse(tmp_path, [row("P01")], ["P01"], moderator_id="")["eligible_participants"] == 0
    assert analyse(tmp_path, [row("P01", session_id="S-OTHER")], ["P01"])["rejected_rows"] == {"SESSION_ID_DOES_NOT_MATCH_REGISTER": 1}
    assert analyse(tmp_path, [row("P01", session_id="")], ["P01"])["eligible_participants"] == 0


def test_identity_fields_that_say_simulated_are_rejected(tmp_path):
    for field, value in (("role", "persona"), ("input_method", "Playwright run"), ("device_browser", "automated check"), ("session_id", "simulated-1")):
        r = analyse(tmp_path, [row("P01", **{field: value})], ["P01"])
        assert r["eligible_participants"] == 0 and sum(r["rejected_rows"].values()) == 1, (field, r["rejected_rows"])


def test_a_participants_genuine_words_about_simulated_data_are_kept_and_flagged_for_the_auditor_not_dropped(tmp_path):
    rows = [row("P01", task_id="T10", accessibility_issues="", notes="It says it is simulated data so nothing about the real market"), row("P02", task_id="T9", notes="the page is an automated offline copy")]
    r = analyse(tmp_path, rows)
    assert r["eligible_rows"] == 2 and r["rejected_rows"] == {} and r["rows_flagged_for_auditor_review"] == ["P01:T10", "P02:T9"]
    assert r["tasks"]["T10"]["comprehension"]["synthetic_vs_real"] == {"CORRECT": 1}, "the synthetic-vs-real comprehension of those participants is counted, not lost"


def test_accessibility_issues_are_shown_only_with_quote_consent_and_unaided_time_is_reported_separately(tmp_path):
    rows = [row("P01", accessibility_issues="no focus ring on Retry", seconds="30"), row("P02", accessibility_issues="chart table unreachable", outcome="PROMPTED", seconds="400")]
    reg = register(tmp_path, ["P01", "P02"])
    lines = [l for l in reg.read_text().splitlines()]
    reg.write_text("\n".join(l.replace("YES,NO", "NO,NO") if l.startswith("P02") else l for l in lines) + "\n")
    r = tool().analyse(write(tmp_path / "s.csv", HEADER, rows), reg)
    issues = {i["participant"]: i["issue"] for i in r["accessibility_issues"]}
    assert issues == {"P01": "no focus ring on Retry", "P02": "[REDACTED: no quote consent recorded]"}
    t = r["tasks"]["T1"]
    assert t["median_seconds_completed"] == 215 and t["median_seconds_unaided"] == 30 and t["n_unaided_timed"] == 1 and t["errors_per_attempt"] == 0


@pytest.mark.parametrize("field,value,reason", [("seconds", "abc", "BAD_NUMERIC:seconds"), ("seconds", "-3", "BAD_NUMERIC:seconds"), ("seconds", "nan", "BAD_NUMERIC:seconds"), ("seconds", "inf", "BAD_NUMERIC:seconds"),
                                                ("seconds", "99999999", "BAD_NUMERIC:seconds"), ("errors", "x", "BAD_NUMERIC:counts"), ("errors", "-1", "BAD_NUMERIC:counts"), ("nav_failures", "2.5", "BAD_NUMERIC:counts"),
                                                ("confidence_1_7", "9", "BAD_NUMERIC:confidence_1_7"), ("confidence_1_7", "0", "BAD_NUMERIC:confidence_1_7"), ("confidence_1_7", "4.5", "BAD_NUMERIC:confidence_1_7"),
                                                ("missingness", "MAYBE", "BAD_GRADE")])
def test_invalid_numbers_and_grades_are_rejected_not_crashing_the_tool(tmp_path, field, value, reason):
    r = analyse(tmp_path, [row("P01", **{field: value})], ["P01"])
    assert r["eligible_rows"] == 0 and r["rejected_rows"] == {reason: 1}


def test_a_duplicate_participant_task_pair_counts_once(tmp_path):
    r = analyse(tmp_path, [row("P01", seconds="30"), row("P01", seconds="31"), row("P01", task_id="T2")], ["P01"])
    assert r["eligible_rows"] == 2 and r["rejected_rows"] == {"DUPLICATE_PARTICIPANT_TASK": 1} and r["tasks"]["T1"]["attempts"] == 1


def test_malformed_ids_and_outcomes_are_rejected(tmp_path):
    r = analyse(tmp_path, [row("alice"), row("P03", outcome="MAYBE"), row("P04")], ["alice", "P03", "P04"])
    assert r["eligible_participants"] == 1 and r["rejected_rows"] == {"BAD_PARTICIPANT_ID": 1, "BAD_OUTCOME": 1}


def three_tasks(i):
    return [row(f"P{i:02d}", task_id=t) for t in ("T1", "T2", "T3")]


def test_fewer_than_six_humans_is_diagnostic_only_and_six_with_real_coverage_is_small_sample(tmp_path):
    five = analyse(tmp_path, [r for i in range(1, 6) for r in three_tasks(i)])
    six = analyse(tmp_path, [r for i in range(1, 7) for r in three_tasks(i)])
    assert five["human_user_validation"] == "DIAGNOSTIC_ONLY" and six["human_user_validation"] == "COMPLETED_SMALL_SAMPLE" and six["participants_with_3_or_more_tasks"] == 6
    assert "approves nothing" in six["note"] and "INDEPENDENT_REVIEW" in six["verification_required"]


def test_six_people_with_one_task_row_each_is_not_a_completed_study(tmp_path):
    r = analyse(tmp_path, [row(f"P{i:02d}") for i in range(1, 7)])
    assert r["eligible_participants"] == 6 and r["human_user_validation"] == "DIAGNOSTIC_ONLY" and r["participants_with_3_or_more_tasks"] == 0


def test_personas_never_dilute_or_inflate_real_results(tmp_path):
    rows = [row("P01", seconds="100"), row("P02", seconds="200")] + [row(f"P{i:02d}", participant_type="PERSONA", seconds="1") for i in range(3, 20)]
    r = analyse(tmp_path, rows, ["P01", "P02"])
    assert r["eligible_participants"] == 2 and r["tasks"]["T1"]["median_seconds_completed"] == 150 and r["tasks"]["T1"]["n_timed"] == 2


def test_times_use_completed_attempts_only_and_small_segments_are_suppressed(tmp_path):
    rows = [row("P01", seconds="30"), row("P02", seconds="90", role="EXPERIENCED"), row("P03", outcome="INCOMPLETE", seconds="600")]
    r = analyse(tmp_path, rows)
    t = r["tasks"]["T1"]
    assert t["median_seconds_completed"] == 60 and t["n_timed"] == 2 and t["outcomes"] == {"UNAIDED": 2, "INCOMPLETE": 1}
    assert r["segments"]["role:EXPERIENCED"] == "SUPPRESSED_N_LT_2" and r["segments"]["input:KEYBOARD"] == 3


def test_no_difference_or_improvement_is_ever_computed_without_a_baseline(tmp_path):
    r = analyse(tmp_path, [row(f"P{i:02d}") for i in range(1, 8)])
    assert r["baseline"] == "NONE_RECORDED" and not any(k in json.dumps(r).lower() for k in ("improvement", "p_value", "significan"))


def test_every_task_in_the_scenarios_is_measured_and_documented():
    text = (REPO / "docs/user-study/task-scenarios.md").read_text()
    assert [f"T{i}" for i in range(1, 13)] == [f"T{i}" for i in range(1, 13) if f"| T{i} |" in text]
    for needed in ("missing", "offline", "synthetic", "keyboard", "forecast"):
        assert needed in text.lower()


# ---------------------------------------------------------------- round-three security review (M5, R9)
def same(pid, **kw):
    """A row for the registered person `pid`, whatever spelling of the id is typed: consent and session ids stay those of the REGISTER entry."""
    canon = pid.strip().upper()
    return row(pid, consent_id=f"C-{canon}", session_id=f"S-{canon}", **kw)


def test_whitespace_and_case_variants_of_an_id_are_one_person_M5(tmp_path):
    rows = [same(variant, task_id=f"T{i + 1}") for i, variant in enumerate(("P01", "P01 ", "  P01", "p01", "P01\t", "P01  "))]
    r = analyse(tmp_path, rows, ["P01"])
    assert r["rejected_rows"] == {}, "the variants must be accepted (otherwise this test proves nothing about counting)"
    assert r["eligible_rows"] == 6 and r["eligible_participants"] == 1 and r["participants_with_3_or_more_tasks"] == 1, r
    assert r["human_user_validation"] == "DIAGNOSTIC_ONLY", "one human, however many spellings of the id, is not a completed study of six"


def test_two_people_split_over_many_spellings_are_still_two_people_M5(tmp_path):
    """The reviewer's repro: 12 rows from 2 people, ids padded differently, previously counted as 8 'participants' and COMPLETED."""
    rows = [same(f"{pid}{pad}", task_id=f"T{i + 1}") for pid in ("P01", "P02") for i, pad in enumerate(("", " ", "  ", "\t", " \t", "   "))]
    r = analyse(tmp_path, rows, ["P01", "P02"])
    assert r["rejected_rows"] == {} and r["eligible_rows"] == 12
    assert r["eligible_participants"] == 2 and r["participants_with_3_or_more_tasks"] == 2 and r["human_user_validation"] == "DIAGNOSTIC_ONLY"


def test_the_same_person_and_task_in_two_spellings_is_a_duplicate_not_two_rows_M5(tmp_path):
    r = analyse(tmp_path, [same("P01", task_id="T1"), same("p01 ", task_id="T1")], ["P01"])
    assert r["eligible_rows"] == 1 and r["rejected_rows"] == {"DUPLICATE_PARTICIPANT_TASK": 1}


def test_a_duplicated_register_key_is_ambiguous_and_usable_by_nobody_M5(tmp_path):
    reg = register(tmp_path, ["P01", "P02"])
    reg.write_text(reg.read_text() + [l for l in reg.read_text().splitlines() if l.startswith("P01")][0].replace("S-1", "S-OTHER") + "\n")
    r = tool().analyse(write(tmp_path / "s.csv", HEADER, [row("P01"), row("P02")]), reg)
    assert r["eligible_participants"] == 1 and r["rejected_rows"] == {"NO_MATCHING_CONSENT_REGISTER_ENTRY": 1}, "P01 is ambiguous (two entries); the last one must not win"


@pytest.mark.parametrize("field,value", [("errors", "3.0"), ("nav_failures", "2.0"), ("confidence_1_7", "5.0"), ("seconds", "90.0")])
def test_integer_valued_floats_are_parsed_once_and_never_crash_later_M5(tmp_path, field, value):
    r = analyse(tmp_path, [row("P01", **{field: value})], ["P01"])
    assert r["eligible_rows"] == 1 and "tasks" in r, r.get("rejected_rows")


def test_a_rejected_rows_free_text_participant_type_is_never_echoed_R9(tmp_path):
    secret_name = "Jane Q Participant jane@example.org"
    r = analyse(tmp_path, [row("P01", participant_type=secret_name), row("P02", participant_type="simulated"), row("P03", participant_type="")], ["P01", "P02", "P03"])
    assert r["rejected_rows"] == {"NOT_HUMAN:OTHER": 1, "NOT_HUMAN:SIMULATED": 1, "NOT_HUMAN:BLANK": 1}
    assert "jane" not in json.dumps(r).lower()


def test_quotes_with_consent_still_lose_email_addresses_and_phone_numbers_R9(tmp_path):
    rows = [row("P01", accessibility_issues="The retry button is hidden; call me on +91 98765 43210 or mail jane.doe@example.org")]
    r = analyse(tmp_path, rows, ["P01"])
    issue = r["accessibility_issues"][0]["issue"]
    assert "98765" not in issue and "example.org" not in issue and "retry button is hidden" in issue and "[REDACTED-IDENTIFIER]" in issue


# ---------------------------------------------------------------- round-four review (R9)
def test_ids_must_be_ascii_so_fullwidth_digits_cannot_make_one_person_several_R9(tmp_path):
    for variant in ("P０１", "P٠١"):                       # fullwidth and Arabic-Indic digits
        r = analyse(tmp_path, [row(variant)], [variant])
        assert r["eligible_participants"] == 0 and r["rejected_rows"] == {"BAD_PARTICIPANT_ID": 1}, variant


@pytest.mark.parametrize("task", ["T 1", "T-1", "1", "T01", "T0", "T13", "T1.0", "task1", ""])
def test_a_task_id_outside_the_protocol_is_rejected_and_cannot_earn_credit_R9(tmp_path, task):
    r = analyse(tmp_path, [same("P01", task_id=task)], ["P01"])
    assert r["eligible_rows"] == 0 and r["rejected_rows"] == {"BAD_TASK_ID": 1}


def test_task_ids_are_case_normalised_and_each_task_counts_once_per_person_R9(tmp_path):
    rows = [same("P01", task_id=t) for t in ("T1", "t1", "T2", " t3 ")]
    r = analyse(tmp_path, rows, ["P01"])
    assert r["eligible_rows"] == 3 and r["rejected_rows"] == {"DUPLICATE_PARTICIPANT_TASK": 1} and r["participants_with_3_or_more_tasks"] == 1


# ---------------------------------------------------------------- final test-quality review (M7, M8, recommended 10-12)
def test_six_people_with_only_two_tasks_each_is_not_a_completed_study_FQ7(tmp_path):
    rows = [same(f"P{i:02d}", task_id=t) for i in range(1, 7) for t in ("T1", "T2")]
    r = analyse(tmp_path, rows)
    assert r["eligible_participants"] == 6 and r["participants_with_3_or_more_tasks"] == 0 and r["human_user_validation"] == "DIAGNOSTIC_ONLY"


def test_five_people_with_three_tasks_and_one_with_two_is_still_diagnostic_FQ7(tmp_path):
    rows = [same(f"P{i:02d}", task_id=t) for i in range(1, 6) for t in ("T1", "T2", "T3")] + [same("P06", task_id=t) for t in ("T1", "T2")]
    r = analyse(tmp_path, rows)
    assert r["eligible_participants"] == 6 and r["participants_with_3_or_more_tasks"] == 5 and r["human_user_validation"] == "DIAGNOSTIC_ONLY"


@pytest.mark.parametrize("quotes_ok", ["", "MAYBE", "Y", "no ", "true", "1", "NO"])
def test_a_participants_quote_is_withheld_unless_consent_is_an_explicit_yes_FQ8(tmp_path, quotes_ok):
    r = analyse(tmp_path, [same("P01", accessibility_issues="the retry button is hidden")], ["P01"], quotes_ok=quotes_ok)
    assert r["accessibility_issues"][0]["issue"] == "[REDACTED: no quote consent recorded]", repr(quotes_ok)


@pytest.mark.parametrize("quotes_ok", ["YES", "yes", " Yes "])
def test_an_explicit_yes_in_any_case_releases_the_quote_FQ8(tmp_path, quotes_ok):
    r = analyse(tmp_path, [same("P01", accessibility_issues="the retry button is hidden")], ["P01"], quotes_ok=quotes_ok)
    assert r["accessibility_issues"][0]["issue"] == "the retry button is hidden"


@pytest.mark.parametrize("field", ["missingness", "provenance", "uncertainty", "synthetic_vs_real"])
def test_every_comprehension_grade_is_validated_not_just_the_first_FQ10(tmp_path, field):
    bad = analyse(tmp_path, [same("P01", **{field: "EXCELLENT"})], ["P01"])
    assert bad["eligible_rows"] == 0 and bad["rejected_rows"] == {"BAD_GRADE": 1}, field
    for ok in ("NA", "", "correct", "Partial", "INCORRECT"):
        assert analyse(tmp_path, [same("P01", **{field: ok})], ["P01"])["eligible_rows"] == 1, (field, ok)


def test_task_aggregates_are_exactly_what_the_rows_say_not_a_mean_or_a_default_FQ11(tmp_path):
    rows = [
        same("P01", task_id="T1", outcome="UNAIDED", seconds="10", errors="1", nav_failures="0", confidence_1_7="2", role="NOVICE", input_method="KEYBOARD", accessibility_issues="focus is lost on Retry"),
        same("P02", task_id="T1", outcome="UNAIDED", seconds="20", errors="2", nav_failures="1", confidence_1_7="4", role="NOVICE", input_method="KEYBOARD", accessibility_issues="it said simulated data on the page"),
        same("P03", task_id="T1", outcome="PROMPTED", seconds="100", errors="0", nav_failures="2", confidence_1_7="7", role="EXPERIENCED", input_method="SCREEN_READER"),
        same("P04", task_id="T1", outcome="INCOMPLETE", seconds="", errors="0", nav_failures="0", confidence_1_7="", role="NOVICE", input_method="TOUCH"),
        same("P05", task_id="T1", outcome="UNAIDED", seconds="60", errors="0", nav_failures="0", confidence_1_7="3", role="NOVICE", input_method="TOUCH"),
    ]
    r = analyse(tmp_path, rows)
    t = r["tasks"]["T1"]
    assert t["attempts"] == 5 and t["outcomes"] == {"UNAIDED": 3, "PROMPTED": 1, "INCOMPLETE": 1}
    assert t["median_seconds_completed"] == 40 and t["n_timed"] == 4, "median of 10, 20, 60, 100 (the mean would be 47.5)"
    assert t["median_seconds_unaided"] == 20 and t["n_unaided_timed"] == 3, "median of 10, 20, 60 (the mean would be 30)"
    assert t["errors_total"] == 3 and t["navigation_failures_total"] == 3 and t["errors_per_attempt"] == 0.6
    assert t["median_confidence"] == 3.5 and t["n_confidence"] == 4
    assert r["segments"]["role:NOVICE"] == 4 and r["segments"]["role:EXPERIENCED"] == "SUPPRESSED_N_LT_2"
    assert r["segments"]["input:TOUCH"] == 2, "a segment of exactly two people is reported (the threshold is 2, not 3)"
    assert r["segments"]["input:SCREEN_READER"] == "SUPPRESSED_N_LT_2"
    issues = {i["participant"]: i["issue"] for i in r["accessibility_issues"]}
    assert set(issues) == {"P01", "P02"}, "only rows that actually carry an issue are listed"
    assert r["rows_flagged_for_auditor_review"] == ["P02:T1"], "a participant's own words about simulated data are kept and flagged, not dropped"


@pytest.mark.parametrize("marker", ["persona", "simulated", "simulation", "LLM", "AI-generated", "ai generated", "synthetic user", "Playwright", "automated", "bot", "Bot"])
def test_every_simulation_marker_in_an_identity_field_rejects_the_row_FQ12(tmp_path, marker):
    for field in ("role", "input_method", "device_browser"):
        r = analyse(tmp_path, [same("P01", **{field: f"{marker} user"})], ["P01"])
        assert r["rejected_rows"] == {"IDENTITY_FIELD_INDICATES_SIMULATION": 1}, (field, marker)


@pytest.mark.parametrize("innocent", ["robotics hobbyist", "botanist", "Cobot operator", "automatedly"])
def test_the_markers_match_whole_words_so_ordinary_roles_are_not_rejected_FQ12(tmp_path, innocent):
    assert analyse(tmp_path, [same("P01", role=innocent)], ["P01"])["eligible_rows"] == 1, innocent


def test_numeric_bounds_are_pinned_at_their_edges_FQ12(tmp_path):
    ok = analyse(tmp_path, [same("P01", seconds="14400", confidence_1_7="7", errors="1000")], ["P01"])
    assert ok["eligible_rows"] == 1
    for kw, key in ((dict(seconds="14401"), "BAD_NUMERIC:seconds"), (dict(seconds="-1"), "BAD_NUMERIC:seconds"), (dict(confidence_1_7="8"), "BAD_NUMERIC:confidence_1_7"),
                    (dict(confidence_1_7="0"), "BAD_NUMERIC:confidence_1_7"), (dict(errors="1001"), "BAD_NUMERIC:counts"), (dict(errors="-1"), "BAD_NUMERIC:counts"), (dict(nav_failures="nan"), "BAD_NUMERIC:counts")):
        r = analyse(tmp_path, [same("P01", **kw)], ["P01"])
        assert r["rejected_rows"] == {key: 1}, kw


def test_different_spellings_of_a_task_id_aggregate_under_one_task_FQ11(tmp_path):
    rows = [same("P01", task_id="T1"), same("P02", task_id="t1"), same("P03", task_id=" T1 "), same("P01", task_id="t2")]
    r = analyse(tmp_path, rows, ["P01", "P02", "P03"])
    assert sorted(r["tasks"]) == ["T1", "T2"] and r["tasks"]["T1"]["attempts"] == 3, "t1, T1 and ' T1 ' are one task, not three"


# ---------------------------------------------------------------- final UX review (M1, M2 and the coverage fix)
def test_the_keyboard_only_task_K_can_be_recorded_and_is_case_normalised_UXM1(tmp_path):
    rows = [same("P01", task_id="K"), same("P02", task_id="k"), same("P03", task_id=" K ")]
    r = analyse(tmp_path, rows, ["P01", "P02", "P03"])
    assert r["eligible_rows"] == 3 and r["rejected_rows"] == {} and sorted(r["tasks"]) == ["K"] and r["tasks"]["K"]["attempts"] == 3, "K is a protocol task: dropping it would silently lose the keyboard-operability result"


@pytest.mark.parametrize("task", ["K1", "KK", "T2K", "T12K", "k 1", "KEY"])
def test_only_exactly_K_is_accepted_as_the_keyboard_task_UXM1(tmp_path, task):
    r = analyse(tmp_path, [same("P01", task_id=task)], ["P01"])
    assert r["eligible_rows"] == 0 and r["rejected_rows"] == {"BAD_TASK_ID": 1}, task


def test_every_task_the_scenarios_define_is_accepted_by_the_analyser_UXM1(tmp_path):
    """The kit and the analyser must agree: the first column of task-scenarios.md is the set of task ids the sheet will contain."""
    import re as _re
    ids = _re.findall(r"^\| (K|T\d+) \|", (REPO / "docs/user-study/task-scenarios.md").read_text(), _re.M)
    assert ids and "K" in ids and "T12" in ids
    for i, task in enumerate(ids):
        r = analyse(tmp_path, [same("P01", task_id=task)], ["P01"])
        assert r["eligible_rows"] == 1, f"the scenarios define task {task} but the analyser rejects it"


def test_abandoned_attempts_do_not_count_toward_coverage_UX(tmp_path):
    rows = [same(f"P{i:02d}", task_id=t, outcome="INCOMPLETE", seconds="") for i in range(1, 7) for t in ("T1", "T2", "T3")]
    r = analyse(tmp_path, rows)
    assert r["eligible_participants"] == 6 and r["participants_with_3_or_more_tasks"] == 0 and r["human_user_validation"] == "DIAGNOSTIC_ONLY"


def test_the_output_says_it_is_unaudited_and_when_the_audit_must_be_done_UXM2(tmp_path):
    r = analyse(tmp_path, [same("P01")], ["P01"])
    assert r["audit_status"] == "UNAUDITED" and "destruction" in r["audit_must_finish_before"]
    assert "approves nothing" in r["note"]
