#!/usr/bin/env python3
"""Run every collected backend test once in isolated processes; prove completeness.

No added test dependencies. Slow P18 lifecycle cases can be distributed while
preserving pytest's per-process fixture isolation. All app source hashes must
remain unchanged during the run. Only disposable databases and loopback sockets.
Run from repo root: python3 tools/verify_backend_suite.py --output DIR --workers 4
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET


def digest_sources(root):
    files = [p for folder in ('backend/app', 'backend/tests') for p in (root/folder).rglob('*')
             if p.is_file() and p.suffix in ('.py', '.json', '.csv', '.ndjson', '.txt') and '__pycache__' not in p.parts]
    files += list((root/'shared').glob('*.json'))
    files += [p for pattern in ('frontend/local-server.mjs', 'frontend/playwright.runtime.ts', 'backend/requirements*.txt', 'backend/requirements*.lock', 'tools/verify_*.py', 'tools/check_p20_performance.py', 'docs/phase-reports/P20-evidence/performance/lab-budget-v1.json', 'tools/validate_ci.py', '.github/workflows/*.yml', '.python-version', '.node-version') for p in root.glob(pattern)]
    return {str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest() for p in sorted(set(files))}


def case_node(case, modules):
    cls = case.get('classname', '').removeprefix('backend.')
    matches = [m for m in modules if cls == m[:-3].replace('/', '.') or cls.startswith(m[:-3].replace('/', '.')+'.')]
    if not matches:
        raise ValueError('Unknown test module in JUnit: '+cls)
    module = max(matches, key=len)
    extra = cls[len(module[:-3].replace('/', '.')):].lstrip('.')
    return module+'::'+(extra.replace('.', '::')+'::' if extra else '')+case.get('name', '')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--workers', type=int, default=4, choices=range(1, 9))
    parser.add_argument('--prior', type=Path, default=Path('docs/phase-reports/P18-evidence/acceptance-20261104/backend-final-junit.xml'))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    backend = root/'backend'
    python = backend/'.venv312/bin/python'
    out = args.output.resolve(); out.mkdir(parents=True, exist_ok=True)
    before = digest_sources(root)
    env_base = {k:v for k,v in os.environ.items() if not k.startswith(('TR_', 'NEXT_PUBLIC_TR_')) and not any(s in k for s in ('API_KEY', 'PRIVATE_TOKEN', 'SECRET'))}
    env_base.update(AUTO_SCAN_ON_STARTUP='false', DISABLE_SCHEDULER='1')
    collected = subprocess.run([str(python), '-m', 'pytest', '--collect-only', '-q'], cwd=backend, env=env_base, text=True, capture_output=True)
    (out/'backend-collection.log').write_text(collected.stdout+collected.stderr)
    if collected.returncode:
        raise SystemExit('Backend collection failed; see backend-collection.log')
    inventory = [s.strip() for s in collected.stdout.splitlines() if s.startswith('tests/') and '::' in s]
    if not inventory or len(inventory) != len(set(inventory)):
        raise SystemExit('Empty or duplicate collection')
    by_module = defaultdict(list)
    for node in inventory: by_module[node.split('::')[0]].append(node)
    modules = sorted(by_module)
    timings = {}
    if args.prior.is_file():
        for c in ET.parse(args.prior).iter('testcase'):
            try: timings[case_node(c, modules)] = float(c.get('time', 0))
            except ValueError: pass
    tasks = []
    for module, nodes in by_module.items():
        if module.endswith('test_candidates_lifecycle_p18.py') and args.workers > 1:
            tasks.extend((node, max(1, timings.get(node, 5))) for node in nodes)
        else:
            tasks.append((module, max(1, sum(timings.get(n, 1) for n in nodes))))
    groups = [[] for _ in range(args.workers)]; loads = [0.0]*args.workers
    for target, weight in sorted(tasks, key=lambda row:(-row[1], row[0])):
        idx = min(range(args.workers), key=lambda i:loads[i]); groups[idx].append(target); loads[idx] += weight
    (out/'backend-execution-plan.json').write_text(json.dumps({'expected':len(inventory), 'inventory':inventory, 'groups':groups, 'estimated_seconds':loads, 'source_hashes':before}, indent=2))
    print('Collected', len(inventory), 'tests;', len(modules), 'modules;', args.workers, 'isolated groups', flush=True)

    def run(i):
        private = Path(tempfile.mkdtemp(prefix=f'tr-backend-{i}-'))
        (private/'sitecustomize.py').write_text('''import socket
_c=socket.socket.connect
_e=socket.socket.connect_ex
_g=socket.getaddrinfo
def _ok(a): return not isinstance(a,tuple) or a[0] in ('127.0.0.1','::1','localhost','0.0.0.0')
def c(self,a):
 if not _ok(a): raise RuntimeError('NETWORK_DISABLED_FOR_FIXTURE_TESTS')
 return _c(self,a)
def e(self,a):
 if not _ok(a): raise RuntimeError('NETWORK_DISABLED_FOR_FIXTURE_TESTS')
 return _e(self,a)
def g(host,*a,**kw):
 if host not in (None,'127.0.0.1','::1','localhost','0.0.0.0'): raise RuntimeError('NETWORK_DISABLED_FOR_FIXTURE_TESTS')
 return _g(host,*a,**kw)
socket.socket.connect=c
socket.socket.connect_ex=e
socket.getaddrinfo=g
''')
        cmd = [str(python), '-m', 'pytest', *groups[i], '-q', f'--junitxml={out/f"backend-group-{i}.xml"}']
        env = {**env_base, 'SQLITE_DB_PATH':str(private/'legacy.sqlite'), 'PYTHONPATH':str(private)+os.pathsep+str(backend)}
        started = time.time()
        with (out/f'backend-group-{i}.log').open('w') as log:
            proc = subprocess.run(cmd, cwd=backend, env=env, stdout=log, stderr=subprocess.STDOUT)
        result = {'group':i, 'command':cmd, 'cwd':str(backend), 'exit_code':proc.returncode, 'seconds':round(time.time()-started, 2), 'isolated_db':str(private/'legacy.sqlite'), 'network':'LOOPBACK_ONLY'}
        print('Group', i, 'exit', proc.returncode, 'seconds', result['seconds'], flush=True)
        return result
    with ThreadPoolExecutor(max_workers=args.workers) as pool: results = list(pool.map(run, range(args.workers)))
    (out/'backend-execution-results.json').write_text(json.dumps(results, indent=2))
    merged = ET.Element('testsuites'); seen = []; totals = defaultdict(int)
    for i in range(args.workers):
        tree = ET.parse(out/f'backend-group-{i}.xml').getroot()
        for suite in list(tree): suite.set('name', f'backend-group-{i}'); merged.append(suite)
        for case in tree.iter('testcase'):
            seen.append(case_node(case, modules))
            for name in ('failure', 'error', 'skipped'): totals[name] += case.find(name) is not None
    after = digest_sources(root)
    verdict = {'expected':len(inventory), 'executed':len(seen), 'missing':sorted(set(inventory)-set(seen)), 'unexpected':sorted(set(seen)-set(inventory)), 'duplicates':len(seen)-len(set(seen)), 'all_exit_zero':all(r['exit_code']==0 for r in results), 'source_unchanged':before==after, **totals}
    ET.ElementTree(merged).write(out/'backend-final-junit.xml', encoding='utf-8', xml_declaration=True)
    (out/'backend-completeness.json').write_text(json.dumps(verdict, indent=2))
    print(json.dumps(verdict), flush=True)
    return 0 if verdict['all_exit_zero'] and verdict['source_unchanged'] and not any(verdict[k] for k in ('missing','unexpected','duplicates','failure','error')) else 1


if __name__ == '__main__':
    raise SystemExit(main())
