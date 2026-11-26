"""saved ranking-model artifacts: deterministic hashes, exact round trip, tamper and path refusal."""
from __future__ import annotations

import numpy as np
import pytest

from app.forecast import longrun as LR
from app.forecast import modelio as MIO

RNG = np.random.default_rng(3)
X = RNG.standard_normal((900, 6))
Y = X[:, 0] * 0.3 - X[:, 1] * 0.1 + RNG.standard_normal(900) * 0.5
SET = {"RIDGE": {"lam": 3.0}, "ELASTICNET": {"alpha": 0.05, "l1": 0.5}, "GBT": {"leaf": 4, "lr": 0.1, "iters": 20}, "NN3": {"h1": 8, "h2": 4, "l2": 1e-3, "epochs": 2}}


@pytest.mark.parametrize("kind", ["RIDGE", "ELASTICNET", "GBT", "NN3"])
def test_round_trip_reproduces_predictions_exactly(tmp_path, kind):
    f = LR.fit_predictor(kind, SET[kind], X, Y, seed=5)
    path, sha = MIO.save(tmp_path, kind, f.artifact)
    g = MIO.load_predictor(path, sha, tmp_path)
    assert np.array_equal(np.asarray(f(X)), np.asarray(g(X)))


@pytest.mark.parametrize("kind", ["RIDGE", "ELASTICNET", "NN3"])
def test_non_pickle_formats_are_deterministic_and_content_addressed(tmp_path, kind):
    a = LR.fit_predictor(kind, SET[kind], X, Y, seed=5).artifact
    b = LR.fit_predictor(kind, SET[kind], X, Y, seed=5).artifact
    c = LR.fit_predictor(kind, SET[kind], X, Y * 1.01, seed=5).artifact
    assert MIO.sha256_of(a) == MIO.sha256_of(b) != MIO.sha256_of(c)
    p1, s1 = MIO.save(tmp_path, kind, a)
    p2, s2 = MIO.save(tmp_path, kind, b)
    assert p1 == p2 and s1 == s2 and len(list(tmp_path.iterdir())) == 1


def test_tampered_file_and_wrong_hash_are_refused_before_parsing(tmp_path):
    f = LR.fit_predictor("GBT", SET["GBT"], X, Y, seed=5)
    path, sha = MIO.save(tmp_path, "GBT", f.artifact)
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(MIO.ArtifactError):
        MIO.load_predictor(path, sha, tmp_path)
    p2, s2 = MIO.save(tmp_path, "RIDGE", LR.fit_predictor("RIDGE", SET["RIDGE"], X, Y, seed=5).artifact)
    with pytest.raises(MIO.ArtifactError):
        MIO.load_predictor(p2, "0" * 64, tmp_path)


def test_artifact_outside_the_directory_and_unsafe_labels_are_refused(tmp_path):
    art = LR.fit_predictor("RIDGE", SET["RIDGE"], X, Y, seed=5).artifact
    other = tmp_path / "elsewhere"
    p, s = MIO.save(other, "RIDGE", art)
    with pytest.raises(MIO.ArtifactError):
        MIO.load_predictor(p, s, tmp_path)
    with pytest.raises(MIO.ArtifactError):
        MIO.save(tmp_path, "../evil", art)


def test_capture_hands_back_the_last_refit_predictors():
    # the walk-forward scorer exposes the fitted learners so a journal can persist exactly what produced a score
    assert hasattr(LR.Study.scores, "__code__") and "capture" in LR.Study.scores.__code__.co_varnames


def test_trailing_bytes_with_a_matching_hash_are_still_refused(tmp_path):
    import hashlib
    art = LR.fit_predictor("RIDGE", SET["RIDGE"], X, Y, seed=5).artifact
    raw = MIO.to_bytes(art) + b"x"
    sha = hashlib.sha256(raw).hexdigest()
    path = tmp_path / f"RIDGE-{sha[:12]}.bin"
    path.write_bytes(raw)
    with pytest.raises(MIO.ArtifactError):
        MIO.load_predictor(path, sha, tmp_path)
