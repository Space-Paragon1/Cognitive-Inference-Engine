"""Retraining the estimator on check-in answers (scripts/retrain_estimator.py)."""

from __future__ import annotations

import random

import numpy as np
import pytest
from sqlalchemy import create_engine

from engine.db.check_ins import CheckIn, CheckInStore
from engine.db.connection import metadata
from engine.inference.ml_estimator import FEATURE_COLS, load_bundled_model
from scripts import retrain_estimator as rt
from scripts.train_estimator import generate_dataset


def answers(students: int, each: int, seed: int = 1) -> list[CheckIn]:
    """Students who feel loaded when they switch windows a lot, whatever else
    they do: not what the simulated students taught the bundled model."""
    rng = random.Random(seed)
    out = []
    for user in range(1, students + 1):
        for i in range(each):
            switching = rng.uniform(0, 15)
            features = {c: rng.uniform(0, 1) for c in FEATURE_COLS}
            features.update(
                window_change_rate=switching,
                tab_switch_rate=rng.uniform(0, 10),
                compile_error_rate=rng.uniform(0, 5),
                session_duration_min=rng.uniform(0, 120),
            )
            felt = max(1, min(5, round(1 + 4 * switching / 15 + rng.gauss(0, 0.3))))
            out.append(
                CheckIn(
                    id=len(out) + 1,
                    user_id=user,
                    created_at=1e9 + i,
                    felt=felt,
                    load_score=rng.uniform(0, 1),
                    context="shallow_work",
                    confidence=0.8,
                    estimator="ml",
                    features=features,
                    prompted=True,
                    client="web",
                )
            )
    return out


@pytest.fixture(scope="module")
def simulated():
    return generate_dataset(600)


class TestScores:
    def test_perfect_and_off_by_one(self):
        s = rt.score([0.0, 0.5, 1.0], [1, 3, 5])
        assert (s.mae, s.within_one, s.n) == (0.0, 1.0, 3)
        assert s.spearman == pytest.approx(1.0)
        # 0.5 for an answer of 5 is two steps off; 0.75 is one.
        assert rt.score([0.5, 0.75], [5, 5]).within_one == 0.5

    def test_no_rank_correlation_without_spread(self):
        assert rt.score([0.5, 0.5, 0.5], [1, 3, 5]).spearman is None


class TestEvaluate:
    def test_retraining_learns_what_students_feel(self, simulated):
        bundled = rt.fit(np.empty((0, len(FEATURE_COLS))), np.empty(0, dtype=int), simulated)
        r = rt.evaluate(answers(12, 25), bundled, simulated)
        assert (r.answers, r.students, r.enough) == (300, 12, True)
        assert r.retrained.mae < r.bundled.mae
        assert r.better
        text = rt.report(r, rt.MIN_ANSWERS, rt.MIN_STUDENTS, now=1_797_000_000)
        assert '300 "How loaded do you feel?" answers from 12 students' in text
        assert "can replace the bundled one" in text

    def test_too_few_answers_never_replace_the_model(self, simulated):
        bundled = rt.fit(np.empty((0, len(FEATURE_COLS))), np.empty(0, dtype=int), simulated)
        r = rt.evaluate(answers(3, 10), bundled, simulated)
        assert (r.enough, r.better) == (False, False)
        assert "needs at least 200 answers from 10 students" in rt.report(r, 200, 10)

    def test_with_no_answers_at_all(self, simulated):
        r = rt.evaluate([], None, simulated)
        assert (r.answers, r.shown, r.bundled, r.retrained, r.better) == (
            0,
            None,
            None,
            None,
            False,
        )
        assert "| What CLR showed then | – | – | – |" in rt.report(r, 200, 10)


class TestScript:
    def test_measures_reports_and_saves_a_model_the_engine_loads(self, tmp_path, monkeypatch):
        db = create_engine(f"sqlite:///{tmp_path / 'clr.db'}")
        metadata.create_all(db)
        store = CheckInStore(db)
        for c in answers(10, 22):
            store.add(
                c.user_id,
                c.felt,
                {
                    "active": True,
                    "load_score": c.load_score,
                    "context": c.context,
                    "confidence": c.confidence,
                    "estimator": c.estimator,
                    "features": c.features,
                },
                True,
                "web",
                c.created_at,
            )
        import engine.db.connection as connection

        monkeypatch.setattr(connection, "get_engine", lambda *a, **k: db)
        monkeypatch.setattr(rt, "SIMULATED_SAMPLES", 600)
        out, report = tmp_path / "model.joblib", tmp_path / "accuracy.md"

        assert rt.main(["--report", str(report), "--save", "--output", str(out)]) == 0
        assert '220 "How loaded do you feel?" answers from 10 students' in report.read_text()
        model = load_bundled_model(out)
        assert model is not None
        assert model.predict(np.zeros((1, len(FEATURE_COLS)))).shape == (1,)
