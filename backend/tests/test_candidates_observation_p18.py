"""Declared fixture-domain boundary, separate from P16/P17 inference rights."""
import json
from types import SimpleNamespace

import pytest

from app.research.archive_contracts import digest_json
from app.research.candidates import observation as O, service as S
from app.research.candidates.contracts import CandidateError, coerce_spec
from tests import p18_synth as SY


def test_manifest_assertion_is_required_and_hash_bound():
    spec = coerce_spec(SY.make_spec())
    panel = SY.SyntheticPanel(spec, sessions=20)
    assert O.attestation(panel.data)['state'] == 'BOUND_FIXTURE_ASSERTION'
    ref = panel.data.view.refs['PRICE_BARS'][0]
    ref['manifest_json'] = json.dumps({'coverage': {'p18_observation_domain': {'process': O.DOMAIN, 'generator_hash': 'a'*64}}})
    assert O.attestation(panel.data)['state'] == 'BLOCKED'
    assert O.attestation(SimpleNamespace())['state'] == 'BLOCKED'


def test_honest_random_sign_assertion_does_not_match_controlled_domain():
    panel = SY.SyntheticPanel(coerce_spec(SY.make_spec()), sessions=20)
    SY.set_observation_process(panel, 'SYNTHETIC_RANDOM_BLOCK_SIGNS')
    assert O.attestation(panel.data)['reason'] == 'DIRECTIONAL_DOMAIN_ATTESTATION_MISMATCH'


def test_a_strong_signal_in_the_default_unknown_domain_is_blocked():
    out = SY.run_pipeline(SY.make_spec(adoption={'observation_domain': 'UNVERIFIED'}), seed=7100, signal=.5)
    assert out['selection']['selected'] is not None
    assert out['state'] == 'BLOCKED'
    assert 'DIRECTIONAL_DOMAIN_UNVERIFIED' in out['test']['adoption']['blocked']
    assert S._model_id(out['selection'], out['test']) is None


def test_even_a_strong_signal_cannot_override_a_mismatched_assertion():
    raw = SY.make_spec()
    panel = SY.SyntheticPanel(coerce_spec(raw), seed=7100, signal=.5)
    SY.set_observation_process(panel, 'SYNTHETIC_RANDOM_BLOCK_SIGNS')
    out = SY.run_pipeline(raw, _panel=panel)
    assert out['state'] == 'BLOCKED' and 'DIRECTIONAL_DOMAIN_ATTESTATION_MISMATCH' in out['test']['adoption']['blocked']


def test_one_licensed_dataset_cannot_enable_a_controlled_observation(monkeypatch):
    from app.research.candidates import panel as P
    data = SimpleNamespace(view=SimpleNamespace(refs={'PRICE_BARS': [{'rights_mode': 'SYNTHETIC_ONLY'}, {'rights_mode': 'LICENSED'}]}))
    monkeypatch.setattr(P, 'load_data', lambda *a: data)
    with pytest.raises(CandidateError, match='CONTROLLED_OBSERVATION_REQUIRES_ALL_SYNTHETIC_INPUTS'):
        S._open(None, SY.make_spec())


def test_old_test_pass_without_current_policy_never_creates_a_model():
    assert S._model_id({'selected': {'artifact_hash': 'a'*64}}, {'adoption': {'state': 'UNVERIFIED_SHADOW_ONLY'}}) is None


def test_p16_p17_inference_domains_do_not_accept_the_p18_observation_token():
    from app.research.lab.contracts import Uncertainty
    from app.research.candidates.contracts import CandidateUncertainty
    for cls in (Uncertainty, CandidateUncertainty):
        with pytest.raises(ValueError):
            cls(domain=O.DOMAIN)
    assert CandidateUncertainty().domain == 'UNVERIFIED'


def test_domain_is_hashed_in_the_spec_and_does_not_widen_inference():
    from app.research.candidates.contracts import spec_hash
    a = coerce_spec(SY.make_spec())
    b = coerce_spec(SY.make_spec(adoption={'observation_domain': 'UNVERIFIED'}))
    assert spec_hash(a) != spec_hash(b)
    assert a.uncertainty.domain == b.uncertainty.domain == 'UNVERIFIED'


def test_real_archive_assertion_binds_to_the_private_catalogue_without_public_leak(tmp_path, monkeypatch):
    from tests.p18_world import candidate_world
    from app.research.replay import _ref
    world = candidate_world(tmp_path, listings=12, sessions=300)
    data, _ = S._open(world.archive, world.spec_dict())
    bound = O.attestation(data)
    assert bound['state'] == 'BOUND_FIXTURE_ASSERTION'
    refs = data.fingerprint()['datasets']
    assert bound['assertions'][0]['manifest_hash'] in {r['manifest_hash'] for r in refs}
    rows = world.store.datasets(kind='PRICE_BARS', archive_as_of=data.archive_at)
    assert 'manifest_json' not in _ref(rows[0])
    assert 'manifest_json' not in data.view.refs['PRICE_BARS'][0]
    tampered = [dict(r, manifest_json='{}') for r in rows]
    monkeypatch.setattr(world.store, 'datasets', lambda **kw: tampered)
    assert O.attestation(data)['state'] == 'BLOCKED'


@pytest.mark.parametrize('field,bad', [('association_domain','UNVERIFIED'), ('scope','VALIDATED'), ('decision_policy','OLD'), ('attestation','BLOCKED')])
def test_each_model_policy_binding_is_required(field, bad):
    record = {'adoption': {'state':'UNVERIFIED_SHADOW_ONLY'}, 'association_domain':O.DOMAIN,
              'scope':'MECHANICS_DEMONSTRATION_ONLY','decision_policy':'P18_DIRECTIONAL_V2',
              'controls':{'domain_attestation':{'state':'BOUND_FIXTURE_ASSERTION'}}}
    selection = {'selected':{'artifact_hash':'a'*64}}
    assert S._model_id(selection, record) is not None
    if field == 'attestation':
        record['controls']['domain_attestation']['state'] = bad
    else:
        record[field] = bad
    assert S._model_id(selection, record) is None
    assert S._adoption_of([{'kind':'SELECTION','payload':selection},{'kind':'TEST','payload':record}]) == 'BLOCKED'


def test_selection_vetoes_do_not_try_a_runner_up_or_consume_the_test():
    import copy
    out = SY.run_pipeline(SY.make_spec(), seed=7100, signal=.5)
    for kind, reason in [('sign','VALIDATION_DIRECTION_UNSTABLE'), ('thin','VALIDATION_DIRECTION_UNAVAILABLE'), ('failed','TRIAL_FAMILY_INCOMPLETE')]:
        runs = copy.deepcopy(out['runs'])
        for rec, *_ in runs.values():
            if rec['validation_score'] is not None:
                rec['validation_score'] = .9
                rec['baseline_validation_score'] = 0
                if kind == 'sign': rec['folds'][0]['candidate_ic'] = -.1
                if kind == 'thin': rec['folds'][0]['n_evaluable_dates'] = 1
        if kind == 'failed': next(iter(runs.values()))[0]['status'] = 'FAILED'
        result = S._select(out['rows'],out['panel'],out['spec'],out['spec'].model_dump(mode='json'),out['manifest']['trials'],out['plan'],runs,'test',with_diagnostics=False)
        assert result['selected'] is None and reason in result['reasons']
        if kind != 'sign': assert result['outcome'] == 'BLOCKED'
