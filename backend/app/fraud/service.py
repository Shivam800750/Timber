"""Run the rules over customers' recent transactions and record new alerts."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..models import FraudAlert, Transaction, User
from ..services import audit, llm
from . import narrative, rules

LOOKBACK = timedelta(days=90)


def scan_customer(db, user: User, provider=None) -> list[FraudAlert]:
    since = datetime.now(timezone.utc) - LOOKBACK
    txns = db.scalars(select(Transaction).where(Transaction.user_id == user.id, Transaction.ts >= since)).all()
    by_ref = {t.ref: t for t in txns}
    known = set(db.scalars(select(FraudAlert.key).where(FraudAlert.user_id == user.id)).all())
    created = []
    for hit in rules.scan(txns):
        if hit.key in known:
            continue  # a rescan never raises the same alert twice
        cited = [by_ref[r] for r in hit.refs]
        text, source = narrative.write(hit.rule, hit.facts, hit.refs, user.full_name, provider)
        a = FraudAlert(key=hit.key, user_id=user.id, rule=hit.rule, title=hit.title, facts=hit.facts,
                       transaction_refs=hit.refs, score=hit.score, severity=hit.severity, narrative=text,
                       narrative_source=source, findings=narrative.memo_findings(cited))
        db.add(a)
        created.append(a)
    db.commit()
    return created


def scan_all(db, actor_id: int | None = None) -> dict:
    provider = llm.get_provider()
    ids = db.scalars(select(Transaction.user_id).distinct()).all()
    new = []
    for uid in ids:
        u = db.get(User, uid)
        if u:
            new += scan_customer(db, u, provider)
    audit.record(db, actor_id, "fraud_scan", {"customers": len(ids), "new_alerts": len(new),
                                              "by_rule": {r: sum(a.rule == r for a in new) for r in rules.DESCRIPTIONS}})
    return {"customers": len(ids), "new_alerts": len(new)}
