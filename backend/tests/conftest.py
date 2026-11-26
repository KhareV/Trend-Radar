"""Test isolation for machine-local state: the real NSE calendar and the real research log files of this Mac must never influence (or be written by) a test."""
import pytest


@pytest.fixture(autouse=True)
def _no_machine_local_calendar(monkeypatch, tmp_path_factory):
    monkeypatch.setenv("TR_NSE_CALENDAR", str(tmp_path_factory.getbasetemp() / "no-calendar.json"))
