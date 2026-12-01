"""Train the credit risk model, measure it, and check it for bias.

Addresses: explainability (reason codes from a real model), overfitting (cross-validation + a held-out test set
+ regularised models), evaluation (metrics on unseen data), bias (group metrics and a counterfactual check),
and data quality (the validate() gate below refuses to train on bad data).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .dataset import DATA_VERSION, FEATURES, PROTECTED, TARGET, generate, validate

ART = Path(__file__).resolve().parent.parent.parent / "ml_artifacts"
MODEL_VERSION = "credit-risk-1.0"
CUTOFF = 0.45  # decline above this predicted default probability; calibrate per risk appetite


def _candidates():
    return {
        "logistic_l2": Pipeline([("s", StandardScaler()),
                                 ("m", LogisticRegression(C=0.5, max_iter=2000, random_state=0))]),
        "gradient_boosting": HistGradientBoostingClassifier(
            max_depth=4, learning_rate=0.06, max_iter=250, l2_regularization=1.0,
            early_stopping=True, validation_fraction=0.15, random_state=0),
    }


def group_metrics(y, pred, groups) -> dict:
    """Selection rate, approval rate and error rates per group (fairness, CSV: interpretability and bias)."""
    out = {}
    for g in sorted(pd.unique(groups)):
        m = groups == g
        yt, yp = np.asarray(y)[m], np.asarray(pred)[m]
        approve = (yp == 0)
        out[str(g)] = {
            "n": int(m.sum()),
            "approval_rate": round(float(approve.mean()), 4),
            "actual_default_rate": round(float(yt.mean()), 4),
            # Among applicants who would NOT have defaulted, how many were declined anyway.
            "false_decline_rate": round(float((yp[yt == 0] == 1).mean()) if (yt == 0).any() else 0.0, 4),
            "false_approve_rate": round(float((yp[yt == 1] == 0).mean()) if (yt == 1).any() else 0.0, 4),
        }
    rates = [v["approval_rate"] for v in out.values()]
    lo, hi = min(rates), max(rates)
    return {"groups": out,
            # Four-fifths rule: ratio below 0.8 is the conventional disparate-impact flag.
            "disparate_impact_ratio": round(lo / hi, 4) if hi else 1.0,
            "approval_rate_gap": round(hi - lo, 4)}


def counterfactual_check(model, df_test: pd.DataFrame) -> dict:
    """Protected attributes are not features, so flipping them must not change a single decision.
    This proves it empirically rather than by assertion (kit test CR06)."""
    base = (model.predict_proba(df_test[FEATURES])[:, 1] >= CUTOFF).astype(int)
    flips = 0
    for attr in PROTECTED:
        alt = df_test.copy()
        vals = list(pd.unique(df_test[attr]))
        alt[attr] = [vals[(vals.index(v) + 1) % len(vals)] for v in df_test[attr]]
        flipped = (model.predict_proba(alt[FEATURES])[:, 1] >= CUTOFF).astype(int)
        flips += int((flipped != base).sum())
    return {"pairs_tested": int(len(df_test) * len(PROTECTED)), "decision_flips": flips}


def main(n: int = 12_000, seed: int = 42) -> dict:
    df = generate(n, seed)
    issues = validate(df)
    if issues:
        raise SystemExit(f"Data quality gate failed: {issues}")

    X, y = df[FEATURES], df[TARGET]
    X_tr, X_te, y_tr, y_te, g_tr, g_te = train_test_split(
        X, y, df[PROTECTED], test_size=0.25, random_state=seed, stratify=y)

    cv = StratifiedKFold(5, shuffle=True, random_state=seed)
    report = {"model_version": MODEL_VERSION, "data_version": DATA_VERSION, "cutoff": CUTOFF,
              "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "rows": len(df), "features": FEATURES, "protected_attributes_excluded": PROTECTED,
              "candidates": {}}

    best, best_name, best_cv = None, None, -1
    for name, est in _candidates().items():
        scores = cross_val_score(est, X_tr, y_tr, cv=cv, scoring="roc_auc")
        est.fit(X_tr, y_tr)
        tr_auc = roc_auc_score(y_tr, est.predict_proba(X_tr)[:, 1])
        te_auc = roc_auc_score(y_te, est.predict_proba(X_te)[:, 1])
        report["candidates"][name] = {
            "cv_auc_mean": round(float(scores.mean()), 4), "cv_auc_std": round(float(scores.std()), 4),
            "train_auc": round(float(tr_auc), 4), "test_auc": round(float(te_auc), 4),
            "overfit_gap": round(float(tr_auc - te_auc), 4)}
        if scores.mean() > best_cv:
            best, best_name, best_cv = est, name, scores.mean()

    # Calibrate so the predicted probability means what it says; a decision cutoff on an uncalibrated
    # score is not defensible to a regulator.
    model = CalibratedClassifierCV(best, method="isotonic", cv=cv).fit(X_tr, y_tr)
    proba_te = model.predict_proba(X_te)[:, 1]
    pred_te = (proba_te >= CUTOFF).astype(int)

    report["selected_model"] = best_name
    report["test"] = {"auc": round(float(roc_auc_score(y_te, proba_te)), 4),
                      "brier": round(float(brier_score_loss(y_te, proba_te)), 4),
                      "decline_rate": round(float(pred_te.mean()), 4),
                      "n": int(len(y_te))}
    df_te = X_te.copy()
    for p in PROTECTED:
        df_te[p] = g_te[p].values
    report["fairness"] = {p: group_metrics(y_te, pred_te, g_te[p].values) for p in PROTECTED}
    report["counterfactual"] = counterfactual_check(model, df_te)

    ART.mkdir(exist_ok=True)
    joblib.dump({"model": model, "features": FEATURES, "cutoff": CUTOFF,
                 "model_version": MODEL_VERSION, "data_version": DATA_VERSION}, ART / "credit_model.joblib")
    # Background sample for SHAP; small on purpose so explanations stay fast enough for a web request.
    X_tr.sample(min(200, len(X_tr)), random_state=0).to_csv(ART / "background.csv", index=False)
    (ART / "model_card.json").write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    r = main()
    print(json.dumps(r, indent=2))
