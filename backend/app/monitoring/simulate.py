"""Generate demo traffic so the drift dashboard has something to show.

    python -m app.monitoring.simulate --count 300 --days 30                 # applicants like the training data
    python -m app.monitoring.simulate --count 300 --shift debt_rise         # applicants carrying more debt
    python -m app.monitoring.simulate --clear                               # remove all simulated traffic

Applications are filed under a dedicated, signed-out account (simulated-traffic@clearbank.test) and the dashboard
says how many of the applications it shows are simulated, so demo data is never mistaken for real customers.
"""
from __future__ import annotations

import argparse
import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select

from ..bootstrap import bootstrap
from ..db import SessionLocal, engine
from ..ml.dataset import generate
from ..models import Application, Document, User
from ..services import decision, oversight
from .drift import SIMULATED

SHIFTS = {
    "none": lambda r: r,
    "debt_rise": lambda r: {**r, "existing_emi": r["existing_emi"] * 2.2 + 4_000,
                            "card_balance": min(r["card_limit"], r["card_balance"] * 1.8)},
    "income_drop": lambda r: {**r, "monthly_income": max(12_000, r["monthly_income"] * 0.55)},
    "thin_files": lambda r: {**r, "credit_history_months": r["credit_history_months"] * 0.25,
                             "num_enquiries_6m": r["num_enquiries_6m"] + 3},
}


def _user(db) -> User:
    u = db.scalar(select(User).where(User.email == SIMULATED))
    if not u:
        u = User(email=SIMULATED, full_name="Simulated traffic", password_hash=None, role="customer", is_active=False)
        db.add(u)
        db.commit()
    return u


def run(count: int, days: int, shift: str, seed: int = 5) -> int:
    rng = random.Random(seed)
    df = generate(n=max(count * 3, 1000), seed=seed + 100).sample(count, random_state=seed)
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        u = _user(db)
        for _, row in df.iterrows():
            r = SHIFTS[shift](row.to_dict())
            tenure = int(r["tenure_months"])
            loan = max(10_000, min(5_000_000, round(r["requested_emi"] * tenure * 0.8, -3)))
            a = {"loan_amount": float(loan), "tenure_months": tenure, "monthly_income": float(r["monthly_income"]),
                 "existing_emi": float(r["existing_emi"]), "card_limit": float(r["card_limit"]),
                 "card_balance": float(min(r["card_balance"], r["card_limit"])),
                 "credit_history_months": int(r["credit_history_months"]),
                 "num_late_payments_24m": int(r["num_late_payments_24m"]), "num_enquiries_6m": int(r["num_enquiries_6m"])}
            d = decision.decide(a)
            app = Application(user_id=u.id, outcome=d["outcome"], decision=d,
                              created_at=now - timedelta(days=rng.uniform(0, days)), **a)
            oversight.route_new_application(app)
            app.review_status, app.review_reason = "none", None  # keep demo traffic out of the real review queue
            db.add(app)
        db.commit()
    return count


def clear() -> int:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.email == SIMULATED))
        if not u:
            return 0
        ids = db.scalars(select(Application.id).where(Application.user_id == u.id)).all()
        db.execute(delete(Document).where(Document.application_id.in_(ids)))
        n = db.execute(delete(Application).where(Application.user_id == u.id)).rowcount
        db.commit()
        return n


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--count", type=int, default=300)
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--shift", choices=sorted(SHIFTS), default="none")
    p.add_argument("--clear", action="store_true")
    args = p.parse_args()
    bootstrap(engine)
    if args.clear:
        print(f"Removed {clear()} simulated applications.")
    else:
        print(f"Added {run(args.count, args.days, args.shift)} simulated applications ({args.shift}).")
