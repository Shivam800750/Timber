"""SHAP reason codes, and the customer wording built from them.

Faithfulness by construction: every sentence a customer reads comes from REASON_TEXT, keyed by the feature that
SHAP actually ranked. No free text, and no AI, writes a reason. This is what kit control EXP-01 and CFPB 2022-03 ask
for, and it is the pipeline that test CR01 checks.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import shap

ART = Path(__file__).resolve().parent.parent.parent / "ml_artifacts"
TOP_N = 3  # number of principal reasons disclosed, per adverse-action practice
SHAP_SEED = 20261130      # pinned: explanations must be identical on every re-run
SHAP_NSAMPLES = 200       # higher = more stable attributions, slower response

# Plain-language wording per feature. value_fmt turns the raw number into words the applicant can check.
REASON_TEXT = {
    "requested_emi": ("The size of the loan you asked for", lambda v, r: f"the monthly EMI would be ₹{v:,.0f}"),
    "existing_emi": ("Your other monthly loan payments", lambda v, r: f"they come to ₹{v:,.0f} a month"),
    "monthly_income": ("Your income relative to the repayments", lambda v, r: f"your income is ₹{v:,.0f} a month"),
    "card_balance": ("The balance outstanding on your credit card", lambda v, r: f"you owe ₹{v:,.0f}"),
    "card_limit": ("Your available credit card limit", lambda v, r: f"your limit is ₹{v:,.0f}"),
    "credit_history_months": ("The length of your credit history", lambda v, r: f"it is {v:,.0f} months"),
    "num_late_payments_24m": ("Late payments in the last 24 months", lambda v, r: f"we recorded {v:,.0f}"),
    "num_enquiries_6m": ("Recent applications for credit", lambda v, r: f"{v:,.0f} in the last 6 months"),
    "tenure_months": ("The repayment period you chose", lambda v, r: f"{v:,.0f} months"),
}
# What the applicant can actually do about each one. Never invented: one fixed line per feature.
FIX_TEXT = {
    "requested_emi": "Applying for a smaller amount would lower the monthly EMI.",
    "existing_emi": "Reducing or closing another loan would free up monthly income.",
    "monthly_income": "A higher or additional documented income would improve this.",
    "card_balance": "Paying down your card balance would improve this.",
    "card_limit": "A longer record of using credit responsibly can raise your limit over time.",
    "credit_history_months": "This improves on its own as your credit history lengthens.",
    "num_late_payments_24m": "Paying every instalment on time from now on will improve this over the next 24 months.",
    "num_enquiries_6m": "Spacing out new credit applications would help.",
    "tenure_months": "A longer tenure lowers the monthly EMI, though it increases total interest.",
}


@lru_cache(maxsize=1)
def _bundle():
    b = joblib.load(ART / "credit_model.joblib")
    bg = pd.read_csv(ART / "background.csv")[b["features"]]
    # KernelExplainer on the calibrated pipeline: model-agnostic, so swapping the estimator changes nothing here.
    # The wrapper restores column names, because SHAP passes plain arrays and the fitted pipeline expects a frame.
    cols = b["features"]

    def predict(x):
        return b["model"].predict_proba(pd.DataFrame(x, columns=cols))[:, 1]

    b["explainer"] = shap.KernelExplainer(predict, shap.kmeans(bg, 12), link="identity")
    b["background_mean"] = bg.mean()
    return b


def available() -> bool:
    return (ART / "credit_model.joblib").exists() and (ART / "background.csv").exists()


def score(features: dict) -> dict:
    """Return the decision, the probability, and the top SHAP drivers pushing it toward decline."""
    b = _bundle()
    row = pd.DataFrame([{f: float(features[f]) for f in b["features"]}])
    proba = float(b["model"].predict_proba(row)[:, 1][0])
    outcome = "declined" if proba >= b["cutoff"] else "approved"

    # KernelExplainer samples at random, so an unseeded call returns slightly different values each time and can
    # reorder near-tied reasons. A customer must not see different reasons on a refresh, and an auditor must be able
    # to reproduce the explanation, so the seed is pinned (kit controls HAL-06 and EXP-05, tests CR10 and CR14).
    np.random.seed(SHAP_SEED)
    vals = np.asarray(b["explainer"].shap_values(row, nsamples=SHAP_NSAMPLES, silent=True)).reshape(-1)
    order = np.argsort(-vals)  # most risk-increasing first
    drivers = []
    for i in order:
        f = b["features"][i]
        if vals[i] <= 0 and outcome == "declined":
            break  # only disclose factors that actually counted against the applicant
        drivers.append({"feature": f, "shap": round(float(vals[i]), 5), "value": float(row[f].iloc[0])})
        if len(drivers) == TOP_N:
            break

    total = sum(abs(d["shap"]) for d in drivers) or 1.0
    for d in drivers:
        d["impact_pct"] = round(abs(d["shap"]) / total * 100)
    return {"model_version": b["model_version"], "data_version": b["data_version"], "cutoff": b["cutoff"],
            "probability": round(proba, 4), "outcome": outcome, "drivers": drivers}


def to_reasons(scored: dict) -> list[dict]:
    out = []
    for d in scored["drivers"]:
        label, fmt = REASON_TEXT[d["feature"]]
        out.append({"key": d["feature"], "label": label,
                    "text": f"{label}: {fmt(d['value'], d)}.",
                    "impact_pct": d["impact_pct"], "shap": d["shap"]})
    return out


def letter(scored: dict, reasons: list[dict], amount: float, tenure: int, emi: float) -> str:
    if scored["outcome"] == "approved":
        return (f"We are pleased to approve your loan of ₹{amount:,.0f} over {tenure} months. "
                f"The monthly EMI is about ₹{emi:,.0f}.")
    items = " ".join(f"({i}) {r['text']}" for i, r in enumerate(reasons, 1))
    return ("We are unable to approve your loan application. The principal reasons are: " + items +
            " These are the factors that counted most against the application in our scoring model. "
            "Your religion, gender, caste, marital status and location were not used. "
            "You can ask for a human review at any time.")


def fixes(reasons: list[dict]) -> list[dict]:
    return [{"key": r["key"], "text": FIX_TEXT[r["key"]]} for r in reasons]


def verify(features: dict, stored: dict) -> bool:
    """Re-score and confirm the stored decision still matches what the model produces (kit CR01, auditor console).

    Checks three things: the outcome is unchanged, every disclosed reason is one of the model's current top
    drivers in the same order, and every disclosed reason actually appears in the letter the customer received.
    """
    fresh = score(features)
    if fresh["outcome"] != stored["outcome"]:
        return False
    keys = [r["key"] for r in stored.get("reasons", [])]
    if keys and keys != [d["feature"] for d in fresh["drivers"]][:len(keys)]:
        return False
    if not all(r["text"] in stored.get("letter", "") for r in stored.get("reasons", [])):
        return False
    # An approval must not carry adverse-action reasons.
    return not (stored["outcome"] == "approved" and keys)
