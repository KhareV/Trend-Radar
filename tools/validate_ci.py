#!/usr/bin/env python3
"""Validate the closed P20 workflow contract without executing hosted CI."""
import argparse
from pathlib import Path
import re
import yaml

ACTIONS = {
    'actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683',
    'actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065',
    'actions/setup-node@49933ea5288caeca8642d1e84afbd3f7d6820020',
}
REQUIRED = ('tools/validate_ci.py', 'tools/verify_ci.py --plan', '--stage dependencies', '--stage runtime', 'unshare --net')

# Closed command inventory: new commands require explicit policy review.
APPROVED_RUNS = {
    """python -m venv backend/.venv312
backend/.venv312/bin/python -m pip install -r backend/requirements-ci.lock
python -m venv /tmp/tr-p20-audit
/tmp/tr-p20-audit/bin/python -m pip install pip-audit==2.10.1
npm ci --prefix frontend
cd frontend
npx playwright install --with-deps chromium""",
    """backend/.venv312/bin/python tools/validate_ci.py
backend/.venv312/bin/python tools/verify_ci.py --plan --output /tmp/tr-p20-ci""",
    "backend/.venv312/bin/python tools/verify_ci.py --stage dependencies --audit-python /tmp/tr-p20-audit/bin/python --output /tmp/tr-p20-ci",
    "sudo --preserve-env=PATH,PLAYWRIGHT_BROWSERS_PATH unshare --net sh -c 'ip link set lo up; exec backend/.venv312/bin/python tools/verify_ci.py --stage runtime --output /tmp/tr-p20-ci'",
}


def validate(text):
    errors = []
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return ['INVALID_YAML']
    if not isinstance(data, dict):
        return ['INVALID_WORKFLOW']
    if data.get('permissions') != {'contents': 'read'}:
        errors.append('READ_ONLY_PERMISSIONS_REQUIRED')
    if re.search(r'secrets\s*\.|\|\|\s*(true|:)|continue-on-error|allow-failure|set\s+\+e|\b(?:curl|wget|deploy|production_migrate)\b', text, re.I):
        errors.append('UNSAFE_SIDE_EFFECT_OR_MASKED_FAILURE')
    if re.search(r'(?:OPENAI|ANTHROPIC|API_KEY|PRIVATE_TOKEN)|AUTO_SCAN_ON_STARTUP:\s*["\x27]?true|DISABLE_SCHEDULER:\s*["\x27]?0', text, re.I):
        errors.append('UNSAFE_PROVIDER_OR_STARTUP_CONFIGURATION')
    for job in data.get('jobs', {}).values():
        if job.get('runs-on') != 'ubuntu-24.04' or 'if' in job or job.get('environment'):
            errors.append('UNREVIEWED_JOB_CONFIGURATION')
        for step in job.get('steps', []):
            if 'if' in step or step.get('continue-on-error'):
                errors.append('CONDITIONAL_GATE')
            if 'run' in step and step['run'].strip() not in APPROVED_RUNS:
                errors.append('UNREVIEWED_COMMAND')
            if 'uses' in step and step['uses'] not in ACTIONS:
                errors.append('UNPINNED_OR_UNREVIEWED_ACTION')
    for token in REQUIRED:
        if token not in text:
            errors.append('MISSING_GATE:'+token)
    return sorted(set(errors))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('workflow', nargs='?', type=Path, default=Path(__file__).resolve().parents[1]/'.github/workflows/ci.yml')
    args = parser.parse_args()
    errors = validate(args.workflow.read_text())
    print('\n'.join(errors) if errors else 'PASS: P20_CI_V1 policy; hosted CI NOT_RUN')
    return bool(errors)


if __name__ == '__main__':
    raise SystemExit(main())
