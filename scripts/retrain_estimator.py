"""
Retrain the load estimator on what students said, and measure it.

Every "How loaded do you feel?" answer is kept with the eight activity rates
CLR estimated from at that moment (engine/db/check_ins.py). This script turns
those answers into labels (1 very light → 0.0 … 5 overloaded → 1.0) and
compares, on the same answers:

  * what CLR showed the student then (the recorded load score),
  * the bundled model, trained on simulated students (scripts/train_estimator.py),
  * a model trained on the simulated data plus the real answers.

The real-data model is scored by cross-validation grouped by student: it is
always tested on students it never saw, so it can't win by memorising one
person. Each is scored by mean absolute error on the 0..1 scale, how often it
lands within one step of the answer on the 1–5 scale, and rank correlation.

Uses the same database as the engine: CLR_DATABASE_URL if it's set (Railway's
Postgres, for example), or the local data/timeline.db.

Usage:
    python scripts/retrain_estimator.py                      # measure only
    python scripts/retrain_estimator.py --report docs/model-accuracy.md
    python scripts/retrain_estimator.py --save               # replace data/load_estimator.joblib
                                                             # if the real-data model is better

It saves nothing until there are at least --min-answers answers from at least
--min-students students, and then only if the real-data model beats the bundled
one on students it didn't see.
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

from engine.db.check_ins import FELT_MAX, FELT_MIN, CheckIn, felt_as_load  # noqa: E402
from engine.inference.ml_estimator import (  # noqa: E402
    _MODEL_PATH,
    FEATURE_COLS,
    _normalise,
    load_bundled_model,
)
from engine.inference.signal_processor import SignalFeatures  # noqa: E402

MIN_ANSWERS = 200
MIN_STUDENTS = 10
FOLDS = 5
# How much one real answer counts against one simulated sample.
REAL_WEIGHT = 5.0
SIMULATED_SAMPLES = 3000


@dataclass(frozen=True)
class Scores:
    mae: float  # mean absolute error, 0..1 load scale
    within_one: float  # share within one step of the answer on the 1–5 scale
    spearman: Optional[float]
    n: int


def score(pred: Sequence[float], felt: Sequence[int]) -> Scores:
    p = np.clip(np.asarray(pred, dtype=float), 0.0, 1.0)
    y = np.array([felt_as_load(f) for f in felt], dtype=float)
    steps = FELT_MAX - FELT_MIN
    within = np.abs(p * steps - y * steps) <= 1.0
    return Scores(
        mae=float(np.mean(np.abs(p - y))) if len(p) else float("nan"),
        within_one=float(np.mean(within)) if len(p) else float("nan"),
        spearman=_spearman(p, y),
        n=len(p),
    )


def _ranks(x: np.ndarray) -> np.ndarray:
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(len(x), dtype=float)
    ranks[order] = np.arange(len(x), dtype=float)
    # Average the ranks of ties.
    for value in np.unique(x):
        tied = x == value
        ranks[tied] = ranks[tied].mean()
    return ranks


def _spearman(a: np.ndarray, b: np.ndarray) -> Optional[float]:
    if len(a) < 3 or np.ptp(a) == 0 or np.ptp(b) == 0:
        return None
    return float(np.corrcoef(_ranks(a), _ranks(b))[0, 1])


def features_row(features: Dict[str, float]) -> np.ndarray:
    sf = SignalFeatures(**{k: float(features.get(k, 0.0)) for k in FEATURE_COLS})
    return _normalise(sf).flatten()


def dataset(check_ins: Sequence[CheckIn]):
    usable = [c for c in check_ins if c.features]
    X = np.array([features_row(c.features) for c in usable], dtype=np.float32).reshape(
        -1, len(FEATURE_COLS)
    )
    felt = np.array([c.felt for c in usable], dtype=int)
    users = np.array([c.user_id for c in usable], dtype=int)
    shown = [c.load_score for c in usable]
    return usable, X, felt, users, shown


def new_model():
    from sklearn.ensemble import GradientBoostingRegressor
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    return Pipeline(
        [
            ("scaler", StandardScaler()),
            (
                "gbr",
                GradientBoostingRegressor(
                    n_estimators=200,
                    max_depth=3,
                    learning_rate=0.05,
                    subsample=0.8,
                    random_state=42,
                ),
            ),
        ]
    )


def fit(X_real: np.ndarray, felt: np.ndarray, simulated: tuple[np.ndarray, np.ndarray]):
    """Simulated samples keep the model sensible where students haven't answered;
    the real answers, weighted up, move it towards what students feel."""
    X_sim, y_sim = simulated
    X = np.vstack([X_sim, X_real])
    y = np.concatenate([y_sim, np.array([felt_as_load(int(f)) for f in felt])])
    w = np.concatenate([np.ones(len(y_sim)), np.full(len(felt), REAL_WEIGHT)])
    model = new_model()
    model.fit(X, y, gbr__sample_weight=w)
    return model


def cross_validated(
    X: np.ndarray, felt: np.ndarray, users: np.ndarray, simulated
) -> Optional[np.ndarray]:
    """Each answer predicted by a model that never saw that student."""
    from sklearn.model_selection import GroupKFold

    folds = min(FOLDS, len(set(users.tolist())))
    if folds < 2:
        return None
    pred = np.zeros(len(felt))
    for train, test in GroupKFold(n_splits=folds).split(X, felt, users):
        pred[test] = fit(X[train], felt[train], simulated).predict(X[test])
    return pred


@dataclass
class Result:
    answers: int
    students: int
    shown: Optional[Scores]
    bundled: Optional[Scores]
    retrained: Optional[Scores]
    enough: bool
    better: bool


def evaluate(
    check_ins: Sequence[CheckIn],
    bundled_model,
    simulated,
    min_answers: int = MIN_ANSWERS,
    min_students: int = MIN_STUDENTS,
) -> Result:
    usable, X, felt, users, shown = dataset(check_ins)
    students = len(set(users.tolist()))
    shown_pairs = [(s, f) for s, f in zip(shown, felt) if s is not None]
    shown_scores = (
        score([s for s, _ in shown_pairs], [f for _, f in shown_pairs]) if shown_pairs else None
    )
    bundled_scores = (
        score(bundled_model.predict(X), felt) if bundled_model is not None and len(usable) else None
    )
    enough = len(usable) >= min_answers and students >= min_students
    retrained_scores = None
    if len(usable) and students >= 2:
        pred = cross_validated(X, felt, users, simulated)
        retrained_scores = score(pred, felt) if pred is not None else None
    better = bool(
        enough and retrained_scores and bundled_scores and retrained_scores.mae < bundled_scores.mae
    )
    return Result(
        len(usable), students, shown_scores, bundled_scores, retrained_scores, enough, better
    )


def _row(name: str, s: Optional[Scores]) -> str:
    if s is None:
        return f"| {name} | – | – | – |"
    rho = "–" if s.spearman is None else f"{s.spearman:.2f}"
    return f"| {name} | {s.mae:.3f} | {s.within_one:.0%} | {rho} |"


def report(result: Result, min_answers: int, min_students: int, now: Optional[float] = None) -> str:
    when = datetime.fromtimestamp(now or time.time(), tz=timezone.utc).strftime("%Y-%m-%d")
    lines = [
        "# How well CLR's load estimate matches what students feel",
        "",
        f'Measured {when} on {result.answers} "How loaded do you feel?" answers '
        f"from {result.students} students (`python scripts/retrain_estimator.py`).",
        "",
        "| Estimate | Mean error (0–1) | Within one step (1–5) | Rank correlation |",
        "|---|---|---|---|",
        _row("What CLR showed then", result.shown),
        _row("Bundled model (simulated students)", result.bundled),
        _row("Retrained on these answers (tested on unseen students)", result.retrained),
        "",
    ]
    if not result.enough:
        lines.append(
            f"Not enough answers yet to replace the bundled model: it needs at least "
            f"{min_answers} answers from {min_students} students."
        )
    elif result.better:
        lines.append(
            "The retrained model is better on students it didn't see, "
            "so it can replace the bundled one."
        )
    else:
        lines.append(
            "The retrained model isn't better on students it didn't see, so the bundled one stays."
        )
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--save", action="store_true", help="replace the model if the retrained one is better"
    )
    parser.add_argument(
        "--output", type=Path, default=_MODEL_PATH, help="where --save writes the model"
    )
    parser.add_argument("--report", type=Path, help="also write the results as Markdown here")
    parser.add_argument("--days", type=float, default=0, help="only answers from the last N days")
    parser.add_argument("--min-answers", type=int, default=MIN_ANSWERS)
    parser.add_argument("--min-students", type=int, default=MIN_STUDENTS)
    args = parser.parse_args(argv)

    from sqlalchemy import inspect

    from engine.db.check_ins import CheckInStore
    from engine.db.connection import get_engine
    from scripts.train_estimator import generate_dataset

    engine = get_engine()
    if "check_ins" not in inspect(engine).get_table_names():
        print("No check_ins table yet: start the engine once (it runs the migrations).")
        return 1
    since = time.time() - args.days * 86400 if args.days > 0 else 0.0
    check_ins = list(CheckInStore(engine).labelled(since=since))
    simulated = generate_dataset(SIMULATED_SAMPLES)
    bundled = load_bundled_model(_MODEL_PATH)
    result = evaluate(check_ins, bundled, simulated, args.min_answers, args.min_students)
    text = report(result, args.min_answers, args.min_students)
    print(text)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text)
        print(f"Report written to {args.report}")
    if args.save:
        if not result.better:
            print("Not saved: see above.")
            return 0
        import joblib
        import sklearn

        _, X, felt, _, _ = dataset(check_ins)
        model = fit(X, felt, simulated)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(
            {
                "model": model,
                "sklearn_version": sklearn.__version__,
                "features": FEATURE_COLS,
                "trained_on": {"answers": result.answers, "students": result.students},
            },
            args.output,
        )
        print(f"Model saved to {args.output}. The engine loads it when it next starts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
