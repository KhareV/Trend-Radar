"""Timing and causality of the at-cutoff reporting-calendar flag (study D2-at-cutoff). Synthetic events only; no store, no network."""
import datetime as dt

from app.forecast import reportcal as RC

D = dt.date
T = lambda y, m, d, hh=10, mm=0: dt.datetime(y, m, d, hh, mm)


def ev(*items):
    """items: (period_end, filing datetime) -> events dict as load_events builds it."""
    return {pe: (tau, True, "results-listing") for pe, tau in items}


# a stock that filed the Sep-2023 quarter on 14 Nov 2023 (lag 45 days) and the Jun-2023 quarter on 10 Aug 2023
PRIOR = ev((D(2023, 6, 30), T(2023, 8, 10)), (D(2023, 9, 30), T(2023, 11, 14)), (D(2023, 3, 31), T(2023, 5, 20)))


def flag(events, cutoff, entry, exit_, mlag=None, delta=0):
    return RC.known_flag(events, mlag or {}, cutoff, entry, exit_, delta)


def test_prior_lag_of_the_same_quarter_a_year_earlier_fires_inside_the_window():
    # origin Fri 3 Nov 2024: window 4 Nov .. 3 Dec. Sep-2024 quarter, last year's lag 45 d -> predicted 14 Nov 2024
    assert flag(PRIOR, D(2024, 11, 1), D(2024, 11, 4), D(2024, 12, 3))[0] == "F1"


def test_prediction_outside_the_window_is_f0_and_no_prior_is_np_not_f0():
    assert flag(PRIOR, D(2024, 9, 6), D(2024, 9, 9), D(2024, 10, 4))[0] == "F0"
    assert flag({}, D(2024, 11, 1), D(2024, 11, 4), D(2024, 12, 3))[0] == "NP"


def test_a_filing_that_had_already_arrived_resolves_the_quarter():
    done = dict(PRIOR)
    done[D(2024, 9, 30)] = (T(2024, 10, 25), True, "results-listing")
    assert flag(done, D(2024, 11, 1), D(2024, 11, 4), D(2024, 12, 3))[0] == "F0"


def test_a_filing_stamped_after_the_cutoff_is_not_known():
    late = dict(PRIOR)
    late[D(2024, 9, 30)] = (T(2024, 11, 1, 16, 0), True, "results-listing")      # filed 16:00 on the cutoff day, after the 15:30 cutoff
    assert flag(late, D(2024, 11, 1), D(2024, 11, 4), D(2024, 12, 3))[0] == "F1"
    same_minute = dict(PRIOR)
    same_minute[D(2024, 9, 30)] = (T(2024, 11, 1, 15, 30), True, "results-listing")
    assert flag(same_minute, D(2024, 11, 1), D(2024, 11, 4), D(2024, 12, 3))[0] == "F0"       # 15:30 exactly = arrived


def test_post_cutoff_stamps_cannot_change_a_flag():
    base = dict(PRIOR)
    base[D(2024, 9, 30)] = (T(2024, 11, 20), True, "results-listing")                 # the actual future filing date
    want = flag(base, D(2024, 11, 1), D(2024, 11, 4), D(2024, 12, 3))
    for shift in (-30, 5, 30, 400):
        moved = dict(base)
        moved[D(2024, 9, 30)] = (T(2024, 11, 20) + dt.timedelta(days=shift), True, "results-listing")
        if moved[D(2024, 9, 30)][0] <= dt.datetime(2024, 11, 1, 15, 30):
            continue                                                                 # a stamp moved back before the cutoff IS knowledge; only post-cutoff stamps are tested
        assert flag(moved, D(2024, 11, 1), D(2024, 11, 4), D(2024, 12, 3)) == want
    gone = {k: v for k, v in base.items() if k != D(2024, 9, 30)}
    assert flag(gone, D(2024, 11, 1), D(2024, 11, 4), D(2024, 12, 3)) == want


def test_a_missing_prior_year_never_means_no_event():
    thin = ev((D(2023, 6, 30), T(2023, 8, 10)))                                       # Sep-2023 absent
    assert flag(thin, D(2024, 11, 1), D(2024, 11, 4), D(2024, 12, 3))[0] == "NP"


def test_market_comparator_uses_the_median_lag_and_the_resolved_fact():
    ml = {D(2023, 9, 30): 40}                                                         # 30 Sep 2024 + 40 d = 9 Nov 2024
    assert flag({}, D(2024, 11, 1), D(2024, 11, 4), D(2024, 12, 3), ml)[1] == "M1"
    assert flag({}, D(2024, 11, 1), D(2024, 11, 11), D(2024, 12, 3), ml)[1] == "M0"
    done = {D(2024, 9, 30): (T(2024, 10, 30), True, "results-listing")}
    assert flag(done, D(2024, 11, 1), D(2024, 11, 4), D(2024, 12, 3), ml)[1] == "M0"


def test_market_lags_only_read_arrived_filings_and_need_thirty_issuers():
    evs = {f"S{i}": ev((D(2023, 9, 30), T(2023, 11, 10))) for i in range(40)}
    for i in range(100):
        evs[f"LATE{i}"] = ev((D(2023, 9, 30), T(2024, 2, 1)))                          # filed after the cutoff: if read, the median moves to 124 days
    assert RC.market_lags(evs, dt.datetime(2023, 12, 1)) == {D(2023, 9, 30): 41}
    assert RC.market_lags({k: v for k, v in list(evs.items())[:10]}, dt.datetime(2023, 12, 1)) == {}


DATES = tuple((D(2024, 1, 1) + dt.timedelta(days=i)).isoformat() for i in range(0, 400) if (D(2024, 1, 1) + dt.timedelta(days=i)).weekday() < 5)


def idx(s):
    return DATES.index(s)


def test_label_timing_classes():
    t = idx("2024-11-01")
    entry, exit_ = DATES[t + 1], DATES[t + 20]
    mk = lambda tau, timed=True: {D(2024, 9, 30): (tau, timed, "x"), D(2024, 6, 30): (T(2024, 8, 10), True, "x"), D(2025, 3, 31): (T(2025, 5, 10), True, "x"), D(2023, 12, 31): (T(2024, 2, 5), True, "x")}
    assert RC.label_class(mk(T(2024, 11, 14)), DATES, t) == "INSIDE"
    assert RC.label_class(mk(T(2024, 11, 1, 16, 5)), DATES, t) == "PRE_ENTRY"          # after the cutoff, before the entry open
    assert RC.label_class(mk(T(2024, 11, 4, 8, 0)), DATES, t) == "PRE_ENTRY"
    assert RC.label_class(mk(T(2024, 11, 4, 10, 0)), DATES, t) == "INSIDE"
    assert RC.label_class(mk(dt.datetime(2024, 11, 4), False), DATES, t) == "AMBIGUOUS"
    assert RC.label_class(mk(T(2024, 12, 20)), DATES, t) == "NONE"
    assert RC.label_class({}, DATES, t) == "UNKNOWN"
    assert entry == DATES[t + 1] and exit_ == DATES[t + 20]


def test_a_quarter_missing_between_two_present_quarters_is_a_hole_not_a_non_event():
    t = idx("2024-11-01")
    holey = {D(2024, 6, 30): (T(2024, 8, 10), True, "x"), D(2024, 12, 31): (T(2025, 2, 10), True, "x"), D(2023, 12, 31): (T(2024, 2, 5), True, "x"), D(2025, 3, 31): (T(2025, 5, 10), True, "x")}
    assert RC.label_class(holey, DATES, t) == "NONE"                                   # the original rule: absence is a non-event
    assert RC.label_class(holey, DATES, t, holes=True) == "HOLE"
    holey[D(2024, 9, 30)] = (T(2024, 11, 14), True, "x")
    assert RC.label_class(holey, DATES, t, holes=True) == "INSIDE"


def test_first_disclosure_is_the_earliest_original_and_ignores_revisions_and_old_lags():
    old = [{"toDate": "31-Dec-2024", "exchdisstime": "17-Feb-2025 22:32:13", "broadCastDate": "17-Feb-2025 22:31:51"},
           {"toDate": "31-Dec-2024", "exchdisstime": "-", "broadCastDate": "05-Feb-2025 10:00:00"},
           {"toDate": "30-Sep-2024", "exchdisstime": "01-Jun-2025 10:00:00", "broadCastDate": "01-Jun-2025 10:00:00"}]
    new = [{"type_Sub": "Revision", "qe_Date": "31-MAR-2025", "broadcast_Date": "01-Apr-2025 10:00:00"},
           {"type_Sub": "Original", "qe_Date": "31-MAR-2025", "broadcast_Date": "20-May-2025 18:00:00"}]
    fd = RC.first_disclosures(old, new)
    assert fd[D(2024, 12, 31)][0] == dt.datetime(2025, 2, 5, 10, 0)
    assert D(2024, 9, 30) not in fd                                                    # lag > 200 days
    assert fd[D(2025, 3, 31)] == (dt.datetime(2025, 5, 20, 18, 0), True, "integrated-filing")


def test_shift_year_leap_day_and_quarter_ends():
    assert RC.shift_year(D(2024, 2, 29), -1) == D(2023, 2, 28)
    assert RC.quarter_ends_near(D(2024, 11, 1), D(2024, 12, 3)) == [D(2024, 6, 30), D(2024, 9, 30)]


def test_window_edges_are_exact_and_delta_widens_them():
    # prior lag 45 d, Sep-2024 quarter -> predicted 14 Nov 2024
    for entry, exit_, want in ((D(2024, 11, 14), D(2024, 12, 13), "F1"), (D(2024, 11, 15), D(2024, 12, 14), "F0"),
                               (D(2024, 10, 16), D(2024, 11, 14), "F1"), (D(2024, 10, 15), D(2024, 11, 13), "F0")):
        assert flag(PRIOR, D(2024, 11, 1) if entry > D(2024, 11, 1) else D(2024, 10, 11), entry, exit_)[0] == want, (entry, exit_)
    assert flag(PRIOR, D(2024, 11, 1), D(2024, 11, 15), D(2024, 12, 14), delta=1)[0] == "F1"
    assert flag(PRIOR, D(2024, 11, 1), D(2024, 11, 17), D(2024, 12, 14), delta=2)[0] == "F0"


def test_the_study_modules_touch_no_journal_scheduler_or_network_code():
    import ast
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2]
    banned_mods = {"shadow_run", "distshadow", "earnshadow", "shadow", "refresh_all", "scheduled_refresh", "schedule_install", "urllib", "requests", "httpx", "socket", "subprocess", "http"}
    banned_calls = {"emit_all", "append_record", "emit", "journal_write", "write_record"}
    for rel in ("backend/app/forecast/reportcal.py", "tools/personal/d2_calendar.py"):
        tree = ast.parse((root / rel).read_text())
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module:
                mods |= {n.module.split(".")[-1], n.module.split(".")[0]}
        assert not (mods & banned_mods), (rel, mods & banned_mods)
        called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "") for n in ast.walk(tree) if isinstance(n, ast.Call)}
        assert not (called & banned_calls), (rel, called & banned_calls)
    # the runner only writes inside its own output directory
    src = (root / "tools/personal/d2_calendar.py").read_text()
    writers = [l for l in src.splitlines() if "write_text(" in l or "write_bytes(" in l]
    assert 'OUT = BASE / "d2cal"' in src and writers and all("(OUT /" in l for l in writers)


def test_label_pair_returns_original_and_hole_aware_classes_from_one_pass():
    t = idx("2024-11-01")
    holey = {D(2024, 6, 30): (T(2024, 8, 10), True, "x"), D(2024, 12, 31): (T(2025, 2, 10), True, "x"), D(2023, 12, 31): (T(2024, 2, 5), True, "x"), D(2025, 3, 31): (T(2025, 5, 10), True, "x")}
    assert RC.label_pair(holey, DATES, t) == ("NONE", "HOLE")
    assert RC.label_pair(holey, DATES, t, RC.sorted_events(holey)) == ("NONE", "HOLE")
    holey[D(2024, 9, 30)] = (T(2024, 11, 14), True, "x")
    assert RC.label_pair(holey, DATES, t) == ("INSIDE", "INSIDE")
    assert RC.label_pair({}, DATES, t) == ("UNKNOWN", "UNKNOWN")
    assert RC.label_pair({D(2024, 9, 30): (T(2024, 11, 14), True, "x")}, DATES, t) == ("UNKNOWN", "UNKNOWN")       # no disclosure before the origin: absence not verifiable


def test_sorted_events_orders_stamps_and_keeps_the_time_flag():
    e = {D(2024, 3, 31): (T(2024, 5, 20), True, "a"), D(2023, 12, 31): (dt.datetime(2024, 2, 5), False, "b")}
    assert RC.sorted_events(e) == [(dt.datetime(2024, 2, 5), False), (T(2024, 5, 20), True)]


def test_predictions_agree_with_the_flag_and_report_the_prior_source():
    cut, ent, ext = D(2024, 11, 1), D(2024, 11, 4), D(2024, 12, 3)
    pr = RC.predictions(PRIOR, cut, ext)
    assert pr == [(D(2024, 6, 30), D(2024, 8, 10), "results-listing"), (D(2024, 9, 30), D(2024, 11, 14), "results-listing")]
    assert any(ent <= p <= ext for _, p, _ in pr) == (flag(PRIOR, cut, ent, ext)[0] == "F1")
    done = dict(PRIOR)
    done[D(2024, 9, 30)] = (T(2024, 10, 25), True, "integrated-filing")
    assert [e for e, _, _ in RC.predictions(done, cut, ext)] == [D(2024, 6, 30)]
    assert RC.predictions({}, cut, ext) == []


def test_unknown_needs_disclosures_on_both_sides_of_the_origin():
    t = idx("2024-11-01")
    only_before = {D(2024, 6, 30): (T(2024, 8, 10), True, "x")}                        # nothing at or after t+20: absence not verifiable
    only_after = {D(2024, 12, 31): (T(2025, 1, 20), True, "x")}                          # nothing in the 200 sessions before the origin
    both = {D(2024, 6, 30): (T(2024, 8, 10), True, "x"), D(2024, 12, 31): (T(2025, 1, 20), True, "x")}
    assert RC.label_pair(only_before, DATES, t)[0] == "UNKNOWN"
    assert RC.label_pair(only_after, DATES, t)[0] == "UNKNOWN"
    assert RC.label_pair(both, DATES, t)[0] == "NONE"


def test_a_hole_needs_the_quarters_on_both_sides_present():
    t = idx("2024-11-01")
    one_side = {D(2023, 12, 31): (T(2024, 2, 5), True, "x"), D(2024, 6, 30): (T(2024, 8, 10), True, "x"), D(2025, 3, 31): (T(2025, 5, 10), True, "x")}   # Sep-2024 and Dec-2024 absent: Sep has no later neighbour
    assert RC.label_pair(one_side, DATES, t) == ("NONE", "NONE")
