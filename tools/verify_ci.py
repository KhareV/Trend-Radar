#!/usr/bin/env python3
"""P20_CI_V1: local equivalent; each stage retains commands, exits and logs.

--plan executes no checks. Hosted CI always NOT_RUN in this local ledger.
Runtime must run on disposable state, with no external networking. Hosted CI
provides an OS network namespace; backend children also use a socket guard.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 'P20_CI_V1'
NPM_BASELINE_FILES = {
    'frontend/package-lock.json': 'ae05005e9877942a4880e73783f4d3ff75773b6824213a4c92d0c39d2af910c9',
    'frontend/package.json': 'c7aae6b2dd147445922a974a67551c017c3c30eaa5508a5f27670c6af5177622',
}


def npm_advisories(report):
    return {name: {'severity': row['severity'], 'via': sorted((v if isinstance(v, str) else v['source'] for v in row['via']), key=str)}
            for name, row in report.get('vulnerabilities', {}).items()}


def audit_disposition(report, baseline, exit_code):
    """Only identical reviewed moderate/low development findings are tolerated."""
    now, known = npm_advisories(report), npm_advisories(baseline)
    if exit_code not in (0, 1) or 'metadata' not in report or 'error' in report:
        return False
    if any(row['severity'] not in ('low', 'moderate', 'info') for row in now.values()):
        return False
    return all(name in known and row == known[name] for name, row in now.items())


def plan(output, stage, audit_python):
    py = str(ROOT/'backend/.venv312/bin/python')
    rows = []
    if stage in ('dependencies', 'all'):
        rows += [('pip-check', [py, '-m', 'pip', 'check'], ROOT, None),
                 ('pip-audit', [audit_python, '-m', 'pip_audit', '--requirement', str(ROOT/'backend/requirements-ci.lock'), '--format', 'json'], ROOT, None),
                 ('npm-production', ['npm', 'audit', '--omit=dev', '--json'], ROOT/'frontend', None),
                 ('npm-full-diagnostic', ['npm', 'audit', '--json'], ROOT/'frontend', 'reviewed-development-baseline')]
    if stage in ('runtime', 'all'):
        rows += [('policy', [py, 'tools/validate_ci.py'], ROOT, None),
                 ('backend', [py, 'tools/verify_backend_suite.py', '--output', str(output/'backend')], ROOT, None),
                 ('openapi', [py, '-c', 'from app.main import app; s=app.openapi(); assert s["openapi"].startswith("3.1."); print(s["openapi"], len(s["paths"]))'], ROOT/'backend', None),
                 ('frontend', [py, 'tools/verify_frontend_gates.py', '--stage', 'all', '--output', str(output/'frontend')], ROOT, None),
                 ('performance-budget', [py, 'tools/check_p20_performance.py', '--input', str(output/'frontend'/'p20-performance.json'), '--budget', str(ROOT/'docs/phase-reports/P20-evidence/performance/lab-budget-v1.json')], ROOT, None),
                 ('diff-check', ['git', 'diff', '--check'], ROOT, None)]
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', choices=('runtime', 'dependencies', 'all'), default='all')
    parser.add_argument('--plan', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--audit-python', default='/tmp/tr-p16-recovery/audit-env/bin/python')
    args = parser.parse_args()
    output = args.output.resolve(); output.mkdir(parents=True, exist_ok=True)
    rows = plan(output, args.stage, args.audit_python)
    from verify_backend_suite import digest_sources
    before = digest_sources(ROOT)
    metadata = {'source_hashes': before, 'schema': SCHEMA, 'hosted_ci': 'NOT_RUN', 'stage': args.stage, 'status': 'NOT_RUN' if args.plan else 'RUNNING',
                'gates': [{'gate': n, 'command': cmd, 'cwd': str(cwd), 'policy': policy} for n, cmd, cwd, policy in rows]}
    (output/f'ci-{args.stage}-plan.json').write_text(json.dumps(metadata, indent=2)+'\n')
    if args.plan:
        print(json.dumps(metadata, indent=2)); return 0
    if sys.version_info[:3] != (3, 12, 14):
        raise SystemExit('Use pinned Python 3.12.14')
    versions = {name: subprocess.check_output([name, '--version'], text=True).strip() for name in ('node', 'npm')}
    (output/'tool-versions.json').write_text(json.dumps({'python': sys.version, **versions}, indent=2)+'\n')
    if versions != {'node': 'v26.5.0', 'npm': '11.17.0'}:
        raise SystemExit('Use pinned Node 26.5.0 and npm 11.17.0')
    env = {k:v for k,v in os.environ.items() if not k.startswith(('TR_', 'NEXT_PUBLIC_TR_')) and not any(s in k for s in ('API_KEY', 'PRIVATE_TOKEN', 'SECRET'))}
    env.update(AUTO_SCAN_ON_STARTUP='false', DISABLE_SCHEDULER='1', NEXT_TELEMETRY_DISABLED='1')
    results = []
    with tempfile.TemporaryDirectory(prefix='tr-p20-ci-') as private:
        env['SQLITE_DB_PATH'] = str(Path(private)/'legacy.sqlite')
        for name, command, cwd, policy in rows:
            started = time.monotonic()
            proc = subprocess.run(command, cwd=cwd, env=env, capture_output=True)
            (output/(name+'.log')).write_bytes(proc.stdout+proc.stderr)
            passed = proc.returncode == 0
            if policy:
                try:
                    baseline = json.loads((ROOT/'docs/phase-reports/P19-evidence/npm-full-final.json').read_text())
                    passed = audit_disposition(json.loads(proc.stdout), baseline, proc.returncode) and all(sha256((ROOT/path).read_bytes()).hexdigest() == expected for path, expected in NPM_BASELINE_FILES.items())
                except (ValueError, KeyError, OSError, TypeError):
                    passed = False
            result = {'gate': name, 'command': command, 'exit_code': proc.returncode, 'passed': passed,
                      'seconds': round(time.monotonic()-started, 3), 'log': name+'.log', 'policy': policy}
            results.append(result)
            (output/f'ci-{args.stage}-results.json').write_text(json.dumps({'schema': SCHEMA, 'hosted_ci': 'NOT_RUN', 'results': results}, indent=2)+'\n')
            print(name, 'PASS' if passed else 'FAIL', 'exit', proc.returncode, flush=True)
    unchanged = before == digest_sources(ROOT)
    (output/f'ci-{args.stage}-verdict.json').write_text(json.dumps({'schema': SCHEMA, 'hosted_ci': 'NOT_RUN', 'source_unchanged': unchanged, 'all_passed': all(row['passed'] for row in results), 'source_hashes': before}, indent=2)+'\n')
    return 0 if unchanged and all(row['passed'] for row in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
