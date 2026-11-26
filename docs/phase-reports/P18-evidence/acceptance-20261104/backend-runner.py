"""Complete backend verification, four disjoint module groups, no extra dependencies."""
import concurrent.futures
import hashlib
import json
import os
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT=Path('/Users/Home/Downloads/trendradar-milestone-1/Trend-Radar')
BACKEND=ROOT/'backend'
OUT=ROOT/'docs/phase-reports/P18-evidence/acceptance-20261104'
PY=BACKEND/'.venv312/bin/python'
BASE={**os.environ,'AUTO_SCAN_ON_STARTUP':'false','DISABLE_SCHEDULER':'1'}
collection=subprocess.run([str(PY),'-m','pytest','--collect-only','-q'],cwd=BACKEND,env=BASE,text=True,capture_output=True)
(OUT/'backend-collection.log').write_text(collection.stdout+collection.stderr)
assert collection.returncode==0,collection.stderr
inventory=[line.strip() for line in collection.stdout.splitlines() if line.startswith('tests/') and '::' in line]
assert len(inventory)>1800 and len(inventory)==len(set(inventory)),len(inventory)
modules=sorted({s.split('::')[0] for s in inventory})
weights={s:5.0 for s in modules}
old=ET.parse(ROOT/'docs/phase-reports/P18-evidence/backend-final-junit.xml').getroot()
for case in old.iter('testcase'):
 cls=case.attrib.get('classname','')
 matches=[m for m in modules if cls==m[:-3].replace('/','.') or cls.startswith(m[:-3].replace('/','.')+'.')]
 if matches:
  m=max(matches,key=len);weights[m]+=float(case.attrib.get('time',0))
groups=[[] for _ in range(4)]
loads=[0.0]*4
for m in sorted(modules,key=lambda m:(-weights[m],m)):
 i=min(range(4),key=lambda i:loads[i]);groups[i].append(m);loads[i]+=weights[m]
plan={'expected_tests':len(inventory),'expected_modules':len(modules),'groups':groups,'estimated_seconds':loads,'inventory':inventory}
(OUT/'backend-execution-plan.json').write_text(json.dumps(plan,indent=2))
print('collected',len(inventory),'tests in',len(modules),'modules; estimates',loads,flush=True)

def run(i,mods):
 tmp=Path(tempfile.mkdtemp(prefix=f'tr-p18-backend-{i}-'))
 # Loopback and Unix sockets only. No third-party provider traffic from tests.
 (tmp/'sitecustomize.py').write_text('''import socket
_original_connect=socket.socket.connect
_original_connect_ex=socket.socket.connect_ex
_original_addrinfo=socket.getaddrinfo
def _local(address):
 return not isinstance(address,tuple) or address[0] in ('127.0.0.1','::1','localhost','0.0.0.0')
def _connect(self,address):
 if not _local(address): raise RuntimeError('NETWORK_DISABLED_FOR_FIXTURE_TESTS')
 return _original_connect(self,address)
def _connect_ex(self,address):
 if not _local(address): raise RuntimeError('NETWORK_DISABLED_FOR_FIXTURE_TESTS')
 return _original_connect_ex(self,address)
def _addrinfo(host,*args,**kwargs):
 if host not in (None,'127.0.0.1','::1','localhost','0.0.0.0'): raise RuntimeError('NETWORK_DISABLED_FOR_FIXTURE_TESTS')
 return _original_addrinfo(host,*args,**kwargs)
socket.socket.connect=_connect
socket.socket.connect_ex=_connect_ex
socket.getaddrinfo=_addrinfo
''')
 cmd=[str(PY),'-m','pytest',*mods,'-q',f'--junitxml={OUT/f"backend-group-{i}.xml"}']
 env={**BASE,'SQLITE_DB_PATH':str(tmp/'legacy.sqlite'),'PYTHONPATH':str(tmp)+os.pathsep+str(BACKEND)}
 start=time.time()
 with (OUT/f'backend-group-{i}.log').open('w') as fh: result=subprocess.run(cmd,cwd=BACKEND,env=env,stdout=fh,stderr=subprocess.STDOUT)
 row={'group':i,'command':cmd,'exit_code':result.returncode,'seconds':round(time.time()-start,2),'isolated_db':str(tmp/'legacy.sqlite'),'network':'LOOPBACK_ONLY'}
 print('group',i,'exit',result.returncode,'seconds',row['seconds'],flush=True)
 return row
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
 results=list(pool.map(lambda pair:run(*pair),enumerate(groups)))
(OUT/'backend-execution-results.json').write_text(json.dumps(results,indent=2))
merged=ET.Element('testsuites')
seen=[]
for i in range(4):
 r=ET.parse(OUT/f'backend-group-{i}.xml').getroot()
 for suite in list(r):
  suite.set('name',f'backend-group-{i}');merged.append(suite)
 for c in r.iter('testcase'):
  cls=c.get('classname','');matches=[m for m in modules if cls==m[:-3].replace('/','.') or cls.startswith(m[:-3].replace('/','.')+'.')]
  assert matches,cls
  m=max(matches,key=len);extra=cls[len(m[:-3].replace('/','.')):].lstrip('.')
  seen.append(m+'::'+(extra.replace('.','::')+'::' if extra else '')+c.get('name',''))
missing=sorted(set(inventory)-set(seen));unexpected=sorted(set(seen)-set(inventory))
assert not missing and not unexpected and len(seen)==len(set(seen)),(missing,unexpected,len(seen))
ET.ElementTree(merged).write(OUT/'backend-final-junit.xml',encoding='utf-8',xml_declaration=True)
verification={'expected':len(inventory),'executed':len(seen),'missing':missing,'unexpected':unexpected,'duplicates':len(seen)-len(set(seen)),'all_exit_zero':all(r['exit_code']==0 for r in results)}
(OUT/'backend-completeness.json').write_text(json.dumps(verification,indent=2))
print(json.dumps(verification),flush=True)
raise SystemExit(0 if verification['all_exit_zero'] else 1)
