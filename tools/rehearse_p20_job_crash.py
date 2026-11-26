#!/usr/bin/env python3
"""Crash a disposable claimed verification worker, restart and settle once."""
from pathlib import Path
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"))
def blocked(*args,**kwargs):raise RuntimeError("JOB_DRILL_NETWORK_DISABLED")
socket.socket.connect=blocked
socket.create_connection=blocked

def main():
    from pytest import MonkeyPatch
    from tests.p20_world import make_world
    from app.ops.runtime import enqueue, coordinator, run_one
    with tempfile.TemporaryDirectory(prefix="tr-p20-job-drill-") as raw, MonkeyPatch.context() as mp:
        world=make_world(Path(raw).resolve(),mp)
        before=world.generations.pin()
        job=enqueue("disposable-crash-restart")
        env={k:v for k,v in os.environ.items() if not any(s in k for s in ("API_KEY","PRIVATE_TOKEN","SECRET"))}
        env["PYTHONPATH"]=str(ROOT/"backend")
        code='''import os
from app.ops.config import configured_fixture
from app.ops.jobs import JobCoordinator
c=configured_fixture(path_keys=("TR_SERVING_DB_PATH","TR_SERVING_PRIVATE_ROOT"))
j=JobCoordinator(c.database,allowed_kinds=("fixture_verify",),max_pending=8,max_running=1,max_records=512,max_attempts=3,lease_seconds=1)
held=j.claim("crashing-worker")
assert held and held.state=="RUNNING"
os._exit(37)
'''
        started=time.monotonic()
        child=subprocess.run([sys.executable,"-c",code],env=env,cwd=ROOT/"backend",capture_output=True,timeout=10)
        assert child.returncode==37,(child.returncode,child.stderr.decode())
        _,store=coordinator()
        assert store.get(job.job_id).state=="RUNNING"
        time.sleep(1.05)
        assert store.recover_expired()==1
        time.sleep(1.05)
        result=run_one()
        assert result.job_id==job.job_id and result.state=="SUCCEEDED" and result.attempts==2 and result.fence==2
        assert run_one() is None and world.generations.pin()==before
        print(json.dumps({"schema":"P20_JOB_CRASH_DRILL_V1","scope":"DISPOSABLE_SYNTHETIC_ONLY","status":"PASS",
                          "child_crash_exit":child.returncode,"attempts":result.attempts,"fence":result.fence,
                          "settled_jobs":store.counts()["succeeded"],"generation_unchanged":True,"real_scans":0,
                          "elapsed_ms":round((time.monotonic()-started)*1000,3)},indent=2))

if __name__=="__main__":main()
