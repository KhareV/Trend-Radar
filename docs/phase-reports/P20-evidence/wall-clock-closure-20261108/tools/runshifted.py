"""Run a repo fixture server with the application clocks shifted AFTER its world is built: runshifted.py <script> [args...]"""
import os, runpy, sys
sys.path.insert(0, "/Users/Home/Downloads/trendradar-milestone-1/Trend-Radar/backend")
import uvicorn, tr_shift
_run = uvicorn.run
def run(*a, **k):
    tr_shift._install()
    return _run(*a, **k)
uvicorn.run = run
script = sys.argv[1]
sys.argv = sys.argv[1:]
runpy.run_path(script, run_name="__main__")
