"""Scratch-only pytest plugin: advance the application's own clock functions by TR_SIM_OFFSET_S seconds (host clock untouched, stdlib only).

Only function objects are wrapped (never the datetime class), so pydantic/FastAPI annotations are unaffected.  Every module-level reference to an
original clock function (including names imported into test modules) is rebound.  Direct datetime.now() call sites inside other functions and
functions captured as default arguments are NOT shifted; they are listed in the closure report.
"""
import datetime as _dt, importlib, os, sys
_OFF = _dt.timedelta(seconds=float(os.environ.get("TR_SIM_OFFSET_S", "0")))
CLOCKS = [("app.research.archive", "utc_now", "dt"), ("app.research.lab.registry", "utc_now", "dt"), ("app.context.ingest", "utc_now", "dt"),
          ("app.context.service", "now", "dt"), ("app.ai.policy", "now", "dt"),
          ("app.finance.pipeline", "utc_now", "dt"), ("app.finance.service", "now", "dt"), ("app.monitoring.store", "utc_now", "dt")]
# generation timestamps stay real: serving/service.py compares them with a direct datetime.now() that cannot be shifted
# classes whose __init__ captured a clock function as a default argument (rebinding the module name cannot reach those)
DEFAULT_CLOCKS = [("app.research.archive", "ArchiveStore" ), ("app.research.lab.registry", "LabStore"), ("app.monitoring.store", "MonitorStore")]
_done = {}
_RD = _dt.datetime

class _MetaDT(type(_RD)):
    def __instancecheck__(cls, obj): return isinstance(obj, _RD)
    def __subclasscheck__(cls, sub): return issubclass(sub, _RD)

class ShiftedDatetime(_RD, metaclass=_MetaDT):
    """Used ONLY as the `datetime` name inside test modules, so test-side "now" advances with the app clock."""
    @classmethod
    def now(cls, tz=None): return _RD.now(tz) + _OFF
    @classmethod
    def utcnow(cls): return _RD.utcnow() + _OFF


def _wrap(fn, kind):
    if kind == "iso":
        def shifted(*a, **k): return (_dt.datetime.fromisoformat(fn(*a, **k)) + _OFF).isoformat()
    else:
        def shifted(*a, **k): return fn(*a, **k) + _OFF
    shifted.__name__ = getattr(fn, "__name__", "shifted"); shifted.__wrapped_clock__ = True
    return shifted

def _install():
    if _done.get("on"): return
    originals = {}
    only = [x for x in os.environ.get("TR_SIM_ONLY", "").split(",") if x]
    for modname, attr, kind in CLOCKS:
        if only and modname not in only: continue
        mod = importlib.import_module(modname)
        fn = getattr(mod, attr)
        if not getattr(fn, "__wrapped_clock__", False): originals[id(fn)] = (fn, _wrap(fn, kind))
    swapped = {id(orig): new for orig, new in originals.values()}
    for modname, clsname in DEFAULT_CLOCKS:
        cls = getattr(importlib.import_module(modname), clsname, None)
        init = getattr(cls, "__init__", None)
        if init is None: continue
        if init.__defaults__:
            init.__defaults__ = tuple(swapped.get(id(v), v) for v in init.__defaults__)
        if init.__kwdefaults__:
            init.__kwdefaults__ = {k: swapped.get(id(v), v) for k, v in init.__kwdefaults__.items()}
    for name, mod in list(sys.modules.items()):
        if mod is None or not (name.startswith(("app", "tests", "test_"))): continue
        for attr, value in list(vars(mod).items()):
            hit = originals.get(id(value))
            if hit is not None and value is hit[0]:
                try: setattr(mod, attr, hit[1])
                except Exception: pass
    for name, mod in list(sys.modules.items()):
        if mod is not None and name.startswith(("tests.test_", "test_")) and getattr(mod, "datetime", None) is _RD:
            try: setattr(mod, "datetime", ShiftedDatetime)
            except Exception: pass
    _done["on"] = True

def pytest_collection_finish(session):
    if _OFF: _install()
