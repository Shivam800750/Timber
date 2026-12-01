"""Is the model still seeing the kind of applicant it was trained on? (kit MON-04, CSV: pilot to production)

Population stability index (PSI) compares, feature by feature, how recent applications spread across ranges
against how the training data spread across the same ranges:

    PSI = sum over ranges of (recent share - training share) * ln(recent share / training share)

Industry convention reads PSI below 0.1 as stable, 0.1 to 0.25 as worth watching, and above 0.25 as a real shift.
A shifted feature doesn't mean the model is wrong; it means its accuracy figures were measured on a different
population and may no longer hold, so someone should look.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import lru_cache

import numpy as np

from ..ml.dataset import DATA_VERSION, FEATURES, generate
from ..models import Application, ChatLog, DecisionReview, Grievance, User
from ..services import decision

STABLE, WATCH = 0.10, 0.25
MIN_SAMPLE = 50   # below this, PSI is too noisy to act on
EPS = 1e-4
SIMULATED = "simulated-traffic@clearbank.test"

LABEL = {"monthly_income": "Monthly income", "existing_emi": "Other EMIs", "requested_emi": "Requested EMI",
         "card_limit": "Card limit", "card_balance": "Card balance", "credit_history_months": "Credit history",
         "num_late_payments_24m": "Late payments", "num_enquiries_6m": "Credit enquiries", "tenure_months": "Tenure"}


@lru_cache(maxsize=1)
def reference() -> dict:
    """Range boundaries and shares from the training population. Deciles for continuous features; one range per
    value for features with few distinct values (late payments, tenure), where deciles would collapse."""
    df = generate()
    ref = {}
    for f in FEATURES:
        x = df[f].to_numpy(dtype=float)
        uniq = np.unique(x)
        if len(uniq) <= 12:
            edges = (uniq[:-1] + uniq[1:]) / 2  # boundaries halfway between the observed values
            labels = [f"{v:g}" for v in uniq]
        else:
            lo, hi = x.min(), x.max()
            if (x == lo).mean() >= 0.05:
                # A pile-up at the minimum (no credit card, no other loans) gets its own range; otherwise the
                # decile boundaries collapse onto it and every range label is off by one.
                rest = x[x > lo]
                edges = np.concatenate([[lo + 1e-9], np.unique(np.quantile(rest, np.linspace(0.1, 0.9, 9)))])
            else:
                edges = np.unique(np.quantile(x, np.linspace(0.1, 0.9, 9)))
            labels = []
            for i in range(len(edges) + 1):
                a = lo if i == 0 else edges[i - 1]
                b = hi if i == len(edges) else edges[i]
                labels.append(_short(lo) if b - a < 1e-6 else f"{_short(a)}–{_short(b)}")
        counts = np.bincount(np.digitize(x, edges), minlength=len(edges) + 1)
        ref[f] = {"edges": edges, "expected": counts / counts.sum(), "labels": labels}
    return ref


def _short(v: float) -> str:
    return f"{v / 1e5:.1f}L" if v >= 1e5 else (f"{v / 1e3:.0f}K" if v >= 1e3 else f"{v:.0f}")


def psi(expected: np.ndarray, actual: np.ndarray) -> float:
    e, a = np.clip(expected, EPS, None), np.clip(actual, EPS, None)
    return float(np.sum((a - e) * np.log(a / e)))


def status(value: float) -> str:
    return "stable" if value < STABLE else ("watch" if value < WATCH else "shifted")


FIELDS = ("loan_amount", "tenure_months", "monthly_income", "existing_emi", "card_limit", "card_balance",
          "credit_history_months", "num_late_payments_24m", "num_enquiries_6m")


def features_of(app: Application) -> dict:
    a = {k: getattr(app, k) for k in FIELDS}
    emi = app.decision.get("emi") or decision.emi(a["loan_amount"], decision.settings.demo_rate, a["tenure_months"])
    return decision.ml_features(a, emi)


def feature_drift(apps: list[Application]) -> dict:
    ref = reference()
    rows = [features_of(a) for a in apps]
    out = []
    for f in FEATURES:
        r = ref[f]
        if rows:
            x = np.array([row[f] for row in rows], dtype=float)
            counts = np.bincount(np.digitize(x, r["edges"]), minlength=len(r["edges"]) + 1)
            actual = counts / counts.sum()
        else:
            actual = np.zeros_like(r["expected"])
        value = psi(r["expected"], actual) if rows else 0.0
        out.append({"feature": f, "label": LABEL[f], "psi": round(value, 4), "status": status(value),
                    "bins": r["labels"], "expected": [round(v, 4) for v in r["expected"]],
                    "actual": [round(v, 4) for v in actual]})
    out.sort(key=lambda d: -d["psi"])
    enough = len(rows) >= MIN_SAMPLE
    worst = out[0]["status"] if out and enough else "insufficient"
    return {"status": worst, "sample": len(rows), "min_sample": MIN_SAMPLE, "features": out,
            "reference": f"training data ({DATA_VERSION})", "thresholds": {"stable": STABLE, "watch": WATCH}}


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def report(db, days: int = 30) -> dict:
    from sqlalchemy import select

    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    apps = [a for a in db.scalars(select(Application).where(Application.created_at >= start)).all()]
    chats = db.scalars(select(ChatLog).where(ChatLog.created_at >= start)).all()
    flags = db.scalars(select(Grievance).where(Grievance.kind == "wrong_answer", Grievance.created_at >= start)).all()
    reviews = db.scalars(select(DecisionReview).where(DecisionReview.created_at >= start)).all()
    sim = db.scalar(select(User).where(User.email == SIMULATED))
    simulated = sum(1 for a in apps if sim and a.user_id == sim.id)

    series = []
    for i in range(days, -1, -1):
        day = (end - timedelta(days=i)).date()
        da = [a for a in apps if _aware(a.created_at).date() == day]
        dc = [c for c in chats if _aware(c.created_at).date() == day]
        risks = [a.decision["probability"] for a in da if a.decision.get("probability") is not None]
        series.append({
            "date": day.isoformat(), "applications": len(da),
            "decline_rate": round(sum(a.outcome == "declined" for a in da) / len(da), 4) if da else None,
            "mean_risk": round(sum(risks) / len(risks), 4) if risks else None,
            "answers": len(dc),
            "withheld_rate": round(sum(c.withheld for c in dc) / len(dc), 4) if dc else None,
            "declined_rate": round(sum(c.route in ("abstained", "declined_oos", "no_account_data") for c in dc)
                                   / len(dc), 4) if dc else None,
            "flags": sum(1 for g in flags if _aware(g.created_at).date() == day)})

    return {"window_days": days, "from": start.date().isoformat(), "to": end.date().isoformat(),
            "applications": len(apps), "simulated_applications": simulated,
            "decline_rate": round(sum(a.outcome == "declined" for a in apps) / len(apps), 4) if apps else None,
            "answers": len(chats), "wrong_answer_flags": len(flags),
            "reviews": {"count": len(reviews),
                        "overturn_rate": round(sum(r.action == "overturn" for r in reviews) / len(reviews), 4)
                        if reviews else None},
            "drift": feature_drift(apps), "series": series}
