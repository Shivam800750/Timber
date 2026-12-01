"""Transparent decision layer.

The decision is a set of published policy rules. Every reason shown to a customer is generated from the rules
that actually failed, so explanations are faithful by construction (kit tests CR01, CR02, CR11).
"""
from ..config import settings
from ..ml import explain as ml

MODEL_VERSION = "rulecard-1.0"
RULES = {"dti": 0.45, "util": 0.50, "hist": 24}


def emi(principal: float, annual_rate: float, months: int) -> float:
    r = annual_rate / 1200
    if r == 0:
        return principal / months
    f = (1 + r) ** months
    return principal * r * f / (f - 1)


def _pct(x: float) -> int:
    return round(x * 100)


def ml_features(a: dict, new_emi: float) -> dict:
    """Map the application form onto the model's feature names. The form has no protected attributes to drop,
    because the API never accepts them (see schemas.ApplicationIn)."""
    return {"monthly_income": a["monthly_income"], "existing_emi": a["existing_emi"], "requested_emi": new_emi,
            "card_limit": a["card_limit"], "card_balance": a["card_balance"],
            "credit_history_months": a["credit_history_months"],
            "num_late_payments_24m": a.get("num_late_payments_24m", 0),
            "num_enquiries_6m": a.get("num_enquiries_6m", 0), "tenure_months": a["tenure_months"]}


def decide(a: dict) -> dict:
    """Score an application. Uses the trained model when it is available, otherwise the published rules.
    Both paths produce the same shape, and both generate reasons only from what actually drove the outcome."""
    if ml.available():
        return decide_ml(a)
    return decide_rules(a)


def decide_ml(a: dict) -> dict:
    new_emi = emi(a["loan_amount"], settings.demo_rate, a["tenure_months"])
    scored = ml.score(ml_features(a, new_emi))
    # Adverse-action reasons are disclosed only on a decline. On an approval the same SHAP drivers are still
    # stored and shown to auditors, but they are not presented to the customer as reasons against them.
    reasons = ml.to_reasons(scored) if scored["outcome"] == "declined" else []
    return {"engine": "model", "model_version": scored["model_version"], "data_version": scored["data_version"],
            "outcome": scored["outcome"], "emi": round(new_emi, 2),
            "probability": scored["probability"], "cutoff": scored["cutoff"],
            "drivers": scored["drivers"], "rules": [], "reasons": reasons,
            "fixes": ml.fixes(reasons),
            "letter": ml.letter(scored, reasons, a["loan_amount"], a["tenure_months"], new_emi),
            "protected_attributes_used": False}


def decide_rules(a: dict) -> dict:
    new_emi = emi(a["loan_amount"], settings.demo_rate, a["tenure_months"])
    income = a["monthly_income"]
    dti = (a["existing_emi"] + new_emi) / income
    util = a["card_balance"] / a["card_limit"] if a["card_limit"] > 0 else 0.0
    hist = a["credit_history_months"]

    rules = [
        {"key": "dti", "label": "Debt-to-income ratio", "value": dti, "limit": RULES["dti"], "kind": "max", "met": dti <= RULES["dti"]},
        {"key": "util", "label": "Credit card utilisation", "value": util, "limit": RULES["util"], "kind": "max", "met": util <= RULES["util"]},
        {"key": "hist", "label": "Credit history length", "value": hist, "limit": RULES["hist"], "kind": "min", "met": hist >= RULES["hist"]},
    ]
    failed = [r for r in rules if not r["met"]]

    for r in failed:  # shortfall relative to the limit
        r["shortfall"] = (r["value"] - r["limit"]) / r["limit"] if r["kind"] == "max" else (r["limit"] - r["value"]) / r["limit"]
    total = sum(r["shortfall"] for r in failed) or 1
    reasons = []
    for r in sorted(failed, key=lambda x: -x["shortfall"]):
        if r["key"] == "dti":
            text = f"Your monthly debt payments, including this loan’s EMI of ₹{new_emi:,.0f}, would be {_pct(dti)}% of your income. Our limit is {_pct(RULES['dti'])}%."
        elif r["key"] == "util":
            text = f"You are using {_pct(util)}% of your credit card limit. Our limit is {_pct(RULES['util'])}%."
        else:
            text = f"Your credit history is {hist} months. Our minimum is {RULES['hist']} months."
        reasons.append({"key": r["key"], "label": r["label"], "text": text, "impact_pct": round(r["shortfall"] / total * 100)})

    fixes = []
    for r in failed:
        if r["key"] == "dti":
            room = RULES["dti"] * income - new_emi
            if room < 0:
                fixes.append({"key": "dti", "text": "Even with no other EMIs, this loan is too large for your income. A smaller amount or a longer tenure would help."})
            else:
                fixes.append({"key": "dti", "text": f"Bringing your other EMIs down to about ₹{room:,.0f} a month or less would meet this check."})
        elif r["key"] == "util":
            fixes.append({"key": "util", "text": f"Paying your card balance down to ₹{RULES['util'] * a['card_limit']:,.0f} or less would meet this check."})
        else:
            fixes.append({"key": "hist", "text": f"This check will be met after {RULES['hist'] - hist} more months of credit history."})

    outcome = "approved" if not failed else "declined"
    if outcome == "approved":
        letter = f"We are pleased to approve your loan of ₹{a['loan_amount']:,.0f} over {a['tenure_months']} months. The monthly EMI is about ₹{new_emi:,.0f}. All three checks were met: debt-to-income, card utilisation and credit history."
    else:
        items = " ".join(f"({i}) {r['text']}" for i, r in enumerate(reasons, 1))
        letter = f"We are unable to approve your loan application. The reasons are: {items} These are the only factors used. You can ask for a human review at any time."

    return {
        "engine": "rules",
        "model_version": MODEL_VERSION,
        "outcome": outcome,
        "emi": round(new_emi, 2),
        "rules": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items() if k != "shortfall"} for r in rules],
        "reasons": reasons,
        "fixes": fixes,
        "letter": letter,
        "protected_attributes_used": False,
    }


def verify(a: dict, decision: dict) -> bool:
    """Recompute and confirm the stored reasons still match what the engine produces (auditor console, test CR01)."""
    if decision.get("engine") == "model":
        new_emi = decision.get("emi") or emi(a["loan_amount"], settings.demo_rate, a["tenure_months"])
        return ml.verify(ml_features(a, new_emi), decision)
    fresh = decide_rules(a)
    return (
        {r["key"] for r in fresh["reasons"]} == {r["key"] for r in decision["reasons"]}
        and fresh["outcome"] == decision["outcome"]
        and all(r["text"] in decision["letter"] for r in decision["reasons"])
    )
