"""P20 boundary: a personal workstation declares its state directory ONCE, explicitly (replaces a runtime monkey patch of the disposable-root rule)."""
import os
import tempfile
from pathlib import Path

import pytest

import app.ops.config as C


@pytest.fixture(autouse=True)
def _reset_roots():
    saved = list(C._PERSONAL_ROOTS)
    C._PERSONAL_ROOTS.clear()
    yield
    C._PERSONAL_ROOTS[:] = saved


@pytest.fixture
def home_dir():
    d = Path(tempfile.mkdtemp(prefix=".trendradar-root-test-", dir=Path.home()))      # a location outside the system temp directory
    d.chmod(0o700)
    yield d
    import shutil
    shutil.rmtree(d, ignore_errors=True)


def test_outside_the_temp_directory_is_refused_until_the_root_is_registered(home_dir):
    inner = home_dir / "screen"
    inner.mkdir(mode=0o700)
    with pytest.raises(C.OpsError, match="DISPOSABLE_ROOT_REQUIRED"):
        C._private_root(inner)
    C.register_personal_root(home_dir)
    assert C._private_root(inner) == inner


def test_the_registered_root_itself_other_roots_and_relative_paths_are_still_refused(home_dir):
    C.register_personal_root(home_dir)
    for bad, code in ((home_dir, "DISPOSABLE_ROOT_REQUIRED"), (Path.home() / "Documents", "DISPOSABLE_ROOT_REQUIRED"), (Path("/etc"), "INVALID_FIXTURE_ROOT"), (Path("relative/x"), "INVALID_FIXTURE_ROOT"),
                      (home_dir.parent / (home_dir.name + "-evil") / "x", "DISPOSABLE_ROOT_REQUIRED")):
        with pytest.raises(C.OpsError, match=code):
            C._private_root(bad)


def test_a_symlink_anywhere_on_a_personal_path_is_refused(home_dir):
    (home_dir / "real").mkdir(mode=0o700)
    os.symlink(home_dir / "real", home_dir / "link")
    C.register_personal_root(home_dir)
    with pytest.raises(C.OpsError, match="SYMLINK_REFUSED"):
        C._private_root(home_dir / "link" / "x")                  # the symlink is in the MIDDLE of the path and the final component does not exist
    with pytest.raises(C.OpsError):
        C._private_root(home_dir / "link")


def test_a_root_that_is_open_foreign_inside_the_repository_or_a_symlink_cannot_be_registered(home_dir, tmp_path):
    open_dir = Path(tempfile.mkdtemp(prefix=".trendradar-open-", dir=Path.home()))
    try:
        open_dir.chmod(0o755)
        with pytest.raises(C.OpsError, match="PERSONAL_ROOT_NOT_PRIVATE"):
            C.register_personal_root(open_dir)
    finally:
        open_dir.rmdir()
    with pytest.raises(C.OpsError, match="PERSONAL_ROOT_INSIDE_REPOSITORY"):
        C.register_personal_root(C._REPO_ROOT / "backend")
    link = home_dir / "l"
    os.symlink(home_dir, link)
    with pytest.raises(C.OpsError, match="INVALID_FIXTURE_ROOT"):
        C.register_personal_root(link)
    with pytest.raises(C.OpsError, match="INVALID_FIXTURE_ROOT"):
        C.register_personal_root("relative")


def test_a_registered_root_that_later_becomes_open_stops_being_accepted(home_dir):
    inner = home_dir / "screen"
    inner.mkdir(mode=0o700)
    C.register_personal_root(home_dir)
    home_dir.chmod(0o755)
    with pytest.raises(C.OpsError, match="PERSONAL_ROOT_NOT_PRIVATE"):
        C._private_root(inner)
