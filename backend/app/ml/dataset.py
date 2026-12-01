"""Synthetic credit dataset with documented generation rules.

Why synthetic: real lending data with protected attributes is not publicly shareable, and this project must be
reproducible by a marker. The generator below encodes realistic correlations AND a deliberate historical bias so the
fairness tests in Section 6 have something real to detect. Swap in a public dataset (for example UCI "Default of
Credit Card Clients" or the Home Credit data) by producing the same column names; nothing downstream changes.

Protected attributes are generated and stored for FAIRNESS TESTING ONLY. They are never passed to the model:
see FEATURES below, which is the single source of truth for what the model can see.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

DATA_VERSION = "synthetic-1.0"

# The only columns the model is allowed to see.
FEATURES = ["monthly_income", "existing_emi", "requested_emi", "card_limit", "card_balance",
            "credit_history_months", "num_late_payments_24m", "num_enquiries_6m", "tenure_months"]
# Generated for fairness analysis only. Never features.
PROTECTED = ["gender", "region"]
TARGET = "defaulted"


def generate(n: int = 12_000, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)

    gender = rng.choice(["female", "male"], size=n, p=[0.42, 0.58])
    region = rng.choice(["urban", "semi_urban", "rural"], size=n, p=[0.5, 0.3, 0.2])

    # Income depends on region, and women earn less on average: a real-world gap the data should carry,
    # so that a model trained on it can be tested for disparate impact.
    base = np.where(region == "urban", 11.0, np.where(region == "semi_urban", 10.6, 10.3))
    income = np.exp(rng.normal(base, 0.45, n) + np.where(gender == "female", -0.12, 0.0))
    income = np.clip(income, 12_000, 600_000)

    history = np.clip(rng.gamma(3.5, 14, n) + np.where(region == "rural", -8, 0), 0, 400).round()
    card_limit = np.where(rng.random(n) < 0.18, 0, np.clip(income * rng.uniform(0.8, 4.0, n), 10_000, 1_000_000).round(-3))
    util = np.clip(rng.beta(2, 4, n) + rng.normal(0, .08, n), 0, 1)
    card_balance = (card_limit * util).round(-2)
    existing_emi = np.clip(income * rng.beta(1.6, 6, n), 0, income * 0.7).round(-2)
    loan = np.clip(income * rng.uniform(1.5, 14, n), 50_000, 3_000_000).round(-3)
    tenure = rng.choice([12, 24, 36, 48, 60], n, p=[.1, .2, .35, .2, .15])
    r = 12.0 / 1200
    requested_emi = (loan * r * (1 + r) ** tenure / ((1 + r) ** tenure - 1)).round(-1)
    late = rng.poisson(np.clip(0.7 + util * 1.6 - history / 220, 0.05, 4), n)
    enquiries = rng.poisson(np.clip(0.8 + util, 0.1, 5), n)

    dti = (existing_emi + requested_emi) / income
    # Default risk: driven by affordability and repayment record, not by who the applicant is.
    logit = (-3.5 + 4.2 * np.clip(dti, 0, 2) + 1.9 * util + 0.42 * late + 0.14 * enquiries
             - 0.011 * history + rng.normal(0, 0.55, n))
    defaulted = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(int)

    return pd.DataFrame({
        "monthly_income": income.round(-2), "existing_emi": existing_emi, "requested_emi": requested_emi,
        "card_limit": card_limit, "card_balance": card_balance, "credit_history_months": history,
        "num_late_payments_24m": late, "num_enquiries_6m": enquiries, "tenure_months": tenure,
        "gender": gender, "region": region, TARGET: defaulted,
    })


def validate(df: pd.DataFrame) -> list[str]:
    """Data-quality gate. Training refuses to run if this returns anything (CSV problem: data quality)."""
    issues = []
    if df[FEATURES].isna().any().any():
        issues.append("missing values in features")
    if (df["card_balance"] > df["card_limit"]).any():
        issues.append("card balance above limit")
    if (df["monthly_income"] <= 0).any():
        issues.append("non-positive income")
    rate = df[TARGET].mean()
    if not 0.02 < rate < 0.6:
        issues.append(f"implausible default rate {rate:.3f}")
    if set(df[TARGET].unique()) != {0, 1}:
        issues.append("target is not binary")
    leaked = set(PROTECTED) & set(FEATURES)
    if leaked:
        issues.append(f"protected attribute in features: {leaked}")
    return issues
