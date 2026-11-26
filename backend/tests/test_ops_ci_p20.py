"""Closed, read-only reproducible CI policy; these tests never execute workflow jobs."""
from copy import deepcopy
import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT/'tools'/f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


policy = load('validate_ci')
runner = load('verify_ci')


def test_actual_workflow_and_locked_environment():
    assert not policy.validate((ROOT/'.github/workflows/ci.yml').read_text())
    assert (ROOT/'.python-version').read_text().strip() == '3.12.14'
    assert (ROOT/'.node-version').read_text().strip() == '26.5.0'
    lines = (ROOT/'backend/requirements-ci.lock').read_text().splitlines()
    assert all('==' in line and ' @ ' not in line and '/' not in line for line in lines if line and not line.startswith('#'))


@pytest.mark.parametrize('unsafe', [
    'curl https://provider.invalid', 'python -c "import requests; requests.get(\"https://provider.invalid\")"',
    'npm run deploy', 'pytest || true', 'echo ${{ secrets.OPENAI_API_KEY }}',
    'AUTO_SCAN_ON_STARTUP=true python app/scanner.py',
])
def test_added_unreviewed_commands_fail_closed(unsafe):
    doc = yaml.safe_load((ROOT/'.github/workflows/ci.yml').read_text())
    doc['jobs']['verify']['steps'].append({'run': unsafe})
    assert policy.validate(yaml.safe_dump(doc))


@pytest.mark.parametrize('change', ['permissions', 'action', 'skip', 'ignore', 'network'])
def test_weakened_gates_fail(change):
    doc = yaml.safe_load((ROOT/'.github/workflows/ci.yml').read_text())
    job = doc['jobs']['verify']
    if change == 'permissions': doc['permissions'] = {'contents': 'write'}
    if change == 'action': job['steps'][0]['uses'] = 'actions/checkout@v4'
    if change == 'skip': job['steps'][-1]['if'] = 'false'
    if change == 'ignore': job['steps'][-1]['continue-on-error'] = True
    if change == 'network': job['steps'][-1]['run'] = job['steps'][-1]['run'].replace('unshare --net', 'unshare')
    assert policy.validate(yaml.safe_dump(doc))


def test_plan_includes_inventory_and_every_frontend_gate(tmp_path):
    rows = runner.plan(tmp_path, 'all', '/tmp/audit/bin/python')
    names = [row[0] for row in rows]
    assert names == ['pip-check', 'pip-audit', 'npm-production', 'npm-full-diagnostic', 'policy', 'backend', 'openapi', 'frontend', 'performance-budget', 'diff-check']
    assert '--stage' in rows[-3][1] and 'all' in rows[-3][1]


def test_known_advisories_are_diagnostic_not_a_clean_inventory():
    known = {'metadata': {}, 'vulnerabilities': {'dev-tool': {'severity': 'moderate', 'via': [{'source': 123}]}}}
    assert runner.audit_disposition(known, known, 1)
    changed = deepcopy(known)
    changed['vulnerabilities']['dev-tool']['severity'] = 'high'
    assert not runner.audit_disposition(changed, known, 1)
    changed = deepcopy(known)
    changed['vulnerabilities']['dev-tool']['via'] = [{'source': 456}]
    assert not runner.audit_disposition(changed, known, 1)
    assert not runner.audit_disposition({'error': 'network unavailable'}, known, 1)
    assert not runner.audit_disposition(known, known, 2)


@pytest.mark.parametrize("mutation", ["complete", "nan", "over_budget", "missing_sample", "outage_false_live", "invalid_budget"])
def test_measured_performance_policy_rejects_incomplete_or_unsafe_evidence(mutation):
    import json
    performance = load('check_p20_performance')
    report = json.loads((ROOT/'docs/phase-reports/P20-evidence/performance/final-candidate.json').read_text())
    budget = json.loads((ROOT/'docs/phase-reports/P20-evidence/performance/lab-budget-v1.json').read_text())
    if mutation == 'nan': report['samples'][0]['lcp_ms'] = float('nan')
    elif mutation == 'over_budget': report['samples'][0]['cls'] = .9
    elif mutation == 'missing_sample': report['samples'].pop()
    elif mutation == 'outage_false_live': report['samples'][-1]['ui_state'] = 'Live API'
    elif mutation == 'invalid_budget': budget['maximums']['lcp_ms'] = float('inf')
    assert performance.check(report,budget)['status'] == ('PASS' if mutation=='complete' else 'FAIL')
