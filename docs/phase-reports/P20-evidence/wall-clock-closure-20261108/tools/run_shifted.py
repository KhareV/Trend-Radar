#!/usr/bin/env python3
"""Run the recorded r11 backend groups with a shifted clock. usage: run_shifted.py <iso-now|REAL> <outdir> [group,...]"""
import json,os,subprocess,sys,tempfile,time,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path('/Users/Home/Downloads/trendradar-milestone-1/Trend-Radar'); SP=Path('/private/tmp/claude-501/-Users-Home-Downloads-trendradar-milestone-1-Trend-Radar/8c7ace59-c0a0-43b0-b216-3391e386eaa0/scratchpad/sim')
sim,out=sys.argv[1],Path(sys.argv[2]); only=[int(x) for x in sys.argv[3].split(',')] if len(sys.argv)>3 else None
out.mkdir(parents=True,exist_ok=True)
res=json.load(open(ROOT/'docs/phase-reports/P20-evidence/backend-final-r12/backend-execution-results.json'))
backend=ROOT/'backend'
procs=[]
for r in res:
    if only is not None and r['group'] not in only: continue
    cmd=[a for a in r['command']]
    cmd=[a for a in cmd if not a.startswith('--junitxml=')]+['--junitxml='+str(out/f"group-{r['group']}.xml"),'-p','no:cacheprovider','-p','tr_shift']
    priv=Path(tempfile.mkdtemp(prefix=f"tr-sim-{r['group']}-"))
    env={k:v for k,v in os.environ.items() if not k.startswith(('TR_','NEXT_PUBLIC_TR_')) and not any(s in k for s in ('API_KEY','PRIVATE_TOKEN','SECRET'))}
    env.update(AUTO_SCAN_ON_STARTUP='false',DISABLE_SCHEDULER='1',SQLITE_DB_PATH=str(priv/'legacy.sqlite'),PYTHONPATH=os.pathsep.join([str(priv),str(backend),str(SP/'site')]),PYTHONDONTWRITEBYTECODE='1')
    env['TR_SIM_OFFSET_S']=str(float(sim))
    log=open(out/f"group-{r['group']}.log",'w')
    procs.append((r['group'],subprocess.Popen(cmd,cwd=backend,env=env,stdout=log,stderr=subprocess.STDOUT),time.time()))
summary={}
for g,p,t in procs:
    p.wait(); summary[g]={'exit':p.returncode,'seconds':round(time.time()-t,1)}
fails=[]
for g in summary:
    try:
        for c in ET.parse(out/f"group-{g}.xml").iter('testcase'):
            if any(ch.tag in('failure','error') for ch in c): fails.append(c.get('classname','')+'::'+c.get('name'))
    except Exception as e: fails.append(f'group {g} xml unreadable: {e}')
json.dump({'sim_now':sim,'groups':summary,'failed':fails},open(out/'summary.json','w'),indent=1)
print(json.dumps({'sim_now':sim,'groups':summary,'n_failed':len(fails)}))
for f in fails: print('FAIL',f)
