"""P18 admission-domain calibration. Local synthetic data, no provider calls.

Default-domain rates measure a deterministic fail-closed policy, NOT estimator
size. Controlled alternatives demonstrate mechanics under an explicitly known
stable-direction generator. They do not validate that assumption on market data.
Run: backend/.venv312/bin/python tools/p18_sign_switch_calibration.py OUTPUT --worlds 200
"""
import argparse
import hashlib
import json
import random
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))


def one(job):
    name, block, seed = job
    from tests import p18_synth as SY
    from app.research.candidates.contracts import coerce_spec
    known = name == 'controlled_stable_alternative' or name.startswith('false_attestation_sign_')
    spec = SY.make_spec(adoption={'observation_domain': 'CONTROLLED_SYNTHETIC_STABLE_DIRECTION' if known else 'UNVERIFIED'})
    panel = SY.SyntheticPanel(coerce_spec(spec), seed=seed, signal=.5 if name == 'controlled_stable_alternative' else 0)
    if block:
        SY.set_observation_process(panel, 'CONTROLLED_SYNTHETIC_STABLE_DIRECTION' if name.startswith('false_attestation_sign_') else 'SYNTHETIC_RANDOM_BLOCK_SIGNS')
        rng = random.Random(seed + 71000000)
        signs = {b: rng.choice((-1, 1)) for b in range(1 + len(panel.sessions) // block)}
        for d, lab in panel.labels_by.items():
            for lid in lab:
                lab[lid] += .3 * signs[d // block] * panel.raw[d][lid]['momentum_12_1']
    out = SY.run_pipeline(spec, _panel=panel)
    return {'cell': name, 'seed': seed, 'state': out['state'], 'selected': bool(out['selection']['selected']),
            'gate': out.get('test', {}).get('adoption'), 'selection_reasons': out['selection']['reasons']}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--worlds', type=int, default=200)
    parser.add_argument('--workers', type=int, default=2)
    args = parser.parse_args()
    cells = [('null_sign_20', 20), ('null_sign_60', 60), ('null_sign_100', 100), ('null_one_directional_regime', 400), ('null_iid_unknown_domain', 0), ('controlled_stable_alternative', 0), ('false_attestation_sign_20', 20), ('false_attestation_sign_60', 60), ('false_attestation_sign_100', 100)]
    with Pool(args.workers) as pool:
        rows = pool.map(one, [(name, block, 2911000 + i) for name, block in cells for i in range(args.worlds)])
    summary = {}
    for name, _ in cells:
        values = [r for r in rows if r['cell'] == name]
        states = {s: sum(r['state'] == s for r in values) for s in sorted({r['state'] for r in values})}
        summary[name] = {'worlds': len(values), 'selected_for_test': sum(r['selected'] for r in values), 'states': states,
                         'admitted': states.get('UNVERIFIED_SHADOW_ONLY', 0)}
    files = [str(p.relative_to(ROOT)) for p in sorted((ROOT/'backend/app/research/candidates').glob('*.py'))] + ['backend/tests/p18_synth.py', 'backend/tests/p18_world.py', 'tools/p18_sign_switch_calibration.py', 'tools/p18_calibration.py']
    result = {'seed_start': 2911000, 'worlds_per_cell': args.worlds, 'source_hashes': {f: hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files},
              'scope': 'Fail-closed admission of unknown processes; known stable-direction synthetic alternative. Not statistical size or predictive validation.', 'cells': summary, 'rows': rows}
    args.output.write_text(json.dumps(result, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
