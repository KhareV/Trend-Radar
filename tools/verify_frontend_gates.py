#!/usr/bin/env python3
"""Sequential frontend gates: Next builds and test servers share .next.

Run only after implementation/review corrections have stopped. Every command,
exit code and log is retained; a source change invalidates the aggregate verdict.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import secrets
import tempfile
import time


def sources(root):
    paths = [p for directory in ('app', 'components', 'lib', 'tests') for p in (root/'frontend'/directory).rglob('*') if p.suffix in ('.ts', '.tsx', '.css', '.py', '.json')]
    paths += list((root/'backend/app').rglob('*.py'))
    paths += list((root/'frontend').glob('playwright*.config.ts'))
    paths += list((root/'shared').glob('*.json'))
    paths += [root/'frontend/proxy.ts', root/'frontend/next.config.js', root/'frontend/package.json', root/'frontend/package-lock.json', root/'frontend/local-server.mjs', root/'frontend/playwright.runtime.ts']
    paths += [p for pattern in ('tools/verify_*.py', 'tools/check_p20_performance.py', 'docs/phase-reports/P20-evidence/performance/lab-budget-v1.json', 'tools/validate_ci.py', '.github/workflows/*.yml', 'backend/requirements*.txt', 'backend/requirements*.lock', '.python-version', '.node-version') for p in root.glob(pattern)]
    return {str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--stage', choices=('checks', 'browser', 'all'), default='all')
    parser.add_argument('--configs', nargs='*', help='Explicit browser configs; default is every installed browser config')
    parser.add_argument('--snapshot-root', default=None)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    frontend = root/'frontend'
    out = args.output.resolve(); out.mkdir(parents=True, exist_ok=True)
    clean = {k:v for k,v in os.environ.items() if not k.startswith(('NEXT_PUBLIC_TR_V2_', 'TR_')) and not any(s in k for s in ('API_KEY', 'PRIVATE_TOKEN', 'SECRET')) and k not in ('TR_V2_PRIVATE_SNAPSHOT_ROOT', 'TR_P05_BROWSER_SNAPSHOT_ROOT', 'TR_P18_REUSE_FIXTURES')}
    if os.environ.get('TR_BROWSER_EXECUTABLE'): clean['TR_BROWSER_EXECUTABLE'] = os.environ['TR_BROWSER_EXECUTABLE']
    flags = ('ENABLED','FIXTURE_MODE','EVIDENCE','CONTEXT','KNOWLEDGE','RESEARCH','RELATIONSHIPS','MONITOR','REPLAY','LAB','EVENT_STUDIES','CANDIDATES','ASSISTANT','OPS')
    clean.update({f'NEXT_PUBLIC_TR_V2_{flag}':'' for flag in flags})
    clean.update(AUTO_SCAN_ON_STARTUP='false', DISABLE_SCHEDULER='1', NEXT_PUBLIC_BACKEND_URL='http://127.0.0.1:3999')
    clean.update(TR_OPS_FIXTURE_MODE='1', TR_OPS_FIXTURE_CAPABILITY=secrets.token_hex(32), NEXT_TELEMETRY_DISABLED='1')
    clean['TR_P20_PERF_OUTPUT'] = str(out/'p20-performance.json')
    before = sources(root)
    gates = []
    if args.stage in ('checks', 'all'):
        gates += [('unit', ['npx','playwright','test','-c','playwright.v2-unit.config.ts','--workers=4'], {}),
                  ('lint', ['npm','run','lint'], {}), ('typecheck', ['npm','run','typecheck'], {}),
                  ('build-default', ['npm','run','build'], {}),
                  ('build-all-flags', ['npm','run','build'], {f'NEXT_PUBLIC_TR_V2_{f}':'1' for f in flags})]
    if args.stage in ('browser', 'all'):
        configs = args.configs if args.configs is not None else [p.name for p in sorted(frontend.glob('playwright*.config.ts')) if p.name != 'playwright.v2-unit.config.ts']
        for config in configs:
            if not (frontend/config).is_file(): raise SystemExit('Missing browser config: '+config)
            name = config.removeprefix('playwright.').removesuffix('.config.ts')
            gates.append(('browser-'+name, ['npx','playwright','test','-c',config,'--output='+str(out/('artifacts-'+name))], {}))
        if args.configs is None:
            if args.snapshot_root is None:
                private = Path(tempfile.mkdtemp(prefix='tr-ci-private-snapshot-'))
                script = 'from pathlib import Path; from tests.p20_world import build_live; import sys; build_live(Path(sys.argv[1]), population=104)'
                generated = subprocess.run([str(root/'backend/.venv312/bin/python'), '-c', script, str(private)], cwd=root/'backend', env=clean, capture_output=True)
                (out/'private-snapshot-build.log').write_bytes(generated.stdout+generated.stderr)
                if generated.returncode: raise SystemExit('Private snapshot fixture build failed; see private-snapshot-build.log')
                args.snapshot_root = str(private/'snapshot')
            if not Path(args.snapshot_root).is_dir(): raise SystemExit('Private snapshot gate requires a real disposable snapshot')
            gates.append(('private-snapshot', ['npx','playwright','test','-c','playwright.v2-browser.config.ts','--grep','private snapshot','--output='+str(out/'artifacts-private-snapshot')], {'TR_P05_BROWSER_SNAPSHOT_ROOT':args.snapshot_root}))
    rows = []
    for name, command, extra in gates:
        started = time.time()
        with (out/(name+'.log')).open('w') as log:
            result = subprocess.run(command, cwd=frontend, env={**clean, **extra}, stdout=log, stderr=subprocess.STDOUT)
        rows.append({'gate':name, 'command':command, 'cwd':str(frontend), 'environment':extra, 'exit_code':result.returncode, 'seconds':round(time.time()-started,2), 'log':name+'.log'})
        (out/f'frontend-{args.stage}-ledger.json').write_text(json.dumps(rows, indent=2)+'\n')
        print(name, 'exit', result.returncode, 'seconds', rows[-1]['seconds'], flush=True)
    verdict = {'gates':len(rows), 'all_exit_zero':all(r['exit_code']==0 for r in rows), 'source_unchanged':before==sources(root), 'source_hashes':before}
    (out/f'frontend-{args.stage}-verdict.json').write_text(json.dumps(verdict, indent=2)+'\n')
    print(json.dumps({k:v for k,v in verdict.items() if k!='source_hashes'}), flush=True)
    return 0 if verdict['all_exit_zero'] and verdict['source_unchanged'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
