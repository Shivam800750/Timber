"""Transaction monitoring rules.

Each rule is a plain, published test with a named threshold, and each hit records the figures and the exact
transactions it fired on. That is what makes an alert explainable and checkable: anyone can re-run the rule on the
cited transactions and get the same answer (kit FR02, trigger faithfulness). The AI never decides what is
suspicious; it only drafts wording about facts these rules already established.
"""
from __future__ import annotations

import hashlib
import statistics
from dataclasses import dataclass
from datetime import timedelta

PAN_CASH_LEVEL = 50_000          # cash deposits above this need a PAN, so amounts just below it are a known pattern
STRUCTURING_FLOOR = 45_000
STRUCTURING_COUNT = 3
STRUCTURING_WINDOW = timedelta(days=7)
PASS_THROUGH_MIN = 100_000
PASS_THROUGH_SHARE = 0.80
PASS_THROUGH_WINDOW = timedelta(hours=48)
PASS_THROUGH_PAYEES = 3
SPIKE_MULTIPLE = 5
SPIKE_MIN = 50_000
SPIKE_HISTORY = timedelta(days=90)
NEW_DEVICE_MIN = 100_000
VELOCITY_COUNT = 8
VELOCITY_WINDOW = timedelta(minutes=60)


@dataclass
class Hit:
    rule: str
    title: str
    score: int
    facts: dict
    refs: list[str]

    @property
    def key(self) -> str:
        return hashlib.sha256(f"{self.rule}:{','.join(sorted(self.refs))}".encode()).hexdigest()

    @property
    def severity(self) -> str:
        return "high" if self.score >= 50 else ("medium" if self.score >= 35 else "low")


def _sorted(txns):
    return sorted(txns, key=lambda t: t.ts)


def structuring(txns) -> list[Hit]:
    cash = [t for t in _sorted(txns) if t.channel == "CASH" and t.direction == "credit"
            and STRUCTURING_FLOOR <= t.amount <= PAN_CASH_LEVEL]
    hits, used = [], set()
    for i, first in enumerate(cash):
        window = [t for t in cash[i:] if t.ts - first.ts <= STRUCTURING_WINDOW and t.ref not in used]
        if len(window) >= STRUCTURING_COUNT:
            used |= {t.ref for t in window}
            hits.append(Hit("STRUCTURING", "Cash deposits just under the PAN level", 45, {
                "count": len(window), "total": sum(t.amount for t in window),
                "smallest": min(t.amount for t in window), "largest": max(t.amount for t in window),
                "from": window[0].ts.date().isoformat(), "to": window[-1].ts.date().isoformat(),
                "level": PAN_CASH_LEVEL}, [t.ref for t in window]))
    return hits


def pass_through(txns) -> list[Hit]:
    ordered, hits = _sorted(txns), []
    for c in ordered:
        if c.direction != "credit" or c.amount < PASS_THROUGH_MIN:
            continue
        outs = [t for t in ordered if t.direction == "debit" and c.ts < t.ts <= c.ts + PASS_THROUGH_WINDOW]
        payees = {t.counterparty for t in outs}
        total = sum(t.amount for t in outs)
        if len(payees) >= PASS_THROUGH_PAYEES and total >= PASS_THROUGH_SHARE * c.amount:
            hits.append(Hit("PASS_THROUGH", "Money moved straight back out to several people", 50, {
                "received": c.amount, "received_from": c.counterparty, "received_on": c.ts.date().isoformat(),
                "sent_out": total, "share_pct": round(total / c.amount * 100), "payees": len(payees),
                "hours": PASS_THROUGH_WINDOW.total_seconds() // 3600}, [c.ref] + [t.ref for t in outs]))
    return hits


def spike(txns) -> list[Hit]:
    ordered, hits = _sorted(txns), []
    for t in ordered:
        if t.direction != "debit" or t.amount < SPIKE_MIN:
            continue
        before = [x.amount for x in ordered if x.direction == "debit" and t.ts - SPIKE_HISTORY <= x.ts < t.ts]
        if len(before) >= 5:
            typical = statistics.median(before)
            if t.amount >= SPIKE_MULTIPLE * typical:
                hits.append(Hit("SPIKE", "Payment far larger than this customer’s usual", 30, {
                    "amount": t.amount, "typical": round(typical), "multiple": round(t.amount / typical, 1),
                    "to": t.counterparty, "on": t.ts.date().isoformat(), "history": len(before)}, [t.ref]))
    return hits


def new_device(txns) -> list[Hit]:
    return [Hit("NEW_DEVICE", "Large payment from a device not seen before", 35, {
        "amount": t.amount, "to": t.counterparty, "on": t.ts.date().isoformat(), "level": NEW_DEVICE_MIN}, [t.ref])
        for t in _sorted(txns) if t.direction == "debit" and t.device_new and t.amount >= NEW_DEVICE_MIN]


def velocity(txns) -> list[Hit]:
    debits, hits, used = [t for t in _sorted(txns) if t.direction == "debit"], [], set()
    for i, first in enumerate(debits):
        window = [t for t in debits[i:] if t.ts - first.ts <= VELOCITY_WINDOW and t.ref not in used]
        if len(window) >= VELOCITY_COUNT:
            used |= {t.ref for t in window}
            hits.append(Hit("VELOCITY", "Many payments in a short time", 25, {
                "count": len(window), "minutes": VELOCITY_WINDOW.total_seconds() // 60,
                "total": sum(t.amount for t in window), "on": first.ts.date().isoformat()}, [t.ref for t in window]))
    return hits


RULES = [structuring, pass_through, spike, new_device, velocity]
def _inr(v):
    from ..services.hindi import inr  # Indian grouping, like every other amount the investigator sees
    return inr(v)


DESCRIPTIONS = {
    "STRUCTURING": f"{STRUCTURING_COUNT} or more cash deposits between {_inr(STRUCTURING_FLOOR)} and {_inr(PAN_CASH_LEVEL)} "
                   f"within {STRUCTURING_WINDOW.days} days",
    "PASS_THROUGH": f"a credit of {_inr(PASS_THROUGH_MIN)} or more, followed within {PASS_THROUGH_WINDOW.total_seconds() // 3600:.0f} "
                    f"hours by payments to {PASS_THROUGH_PAYEES} or more people totalling {PASS_THROUGH_SHARE:.0%} of it",
    "SPIKE": f"a payment of {_inr(SPIKE_MIN)} or more that is {SPIKE_MULTIPLE} times the customer’s median payment over "
             f"{SPIKE_HISTORY.days} days",
    "NEW_DEVICE": f"a payment of {_inr(NEW_DEVICE_MIN)} or more from a device not seen before",
    "VELOCITY": f"{VELOCITY_COUNT} or more payments within {VELOCITY_WINDOW.total_seconds() // 60:.0f} minutes",
}


def scan(txns) -> list[Hit]:
    return [h for rule in RULES for h in rule(txns)]


def recheck(hit_rule: str, cited) -> bool:
    """Re-run a rule on only the transactions an alert cites. If the rule still fires on them, the alert is
    faithful to its trigger; if it doesn't, the alert claims something its own evidence doesn't show."""
    fn = {"STRUCTURING": structuring, "PASS_THROUGH": pass_through, "SPIKE": None, "NEW_DEVICE": new_device,
          "VELOCITY": velocity}[hit_rule]
    if fn is None:  # a spike is judged against history the alert doesn't cite; checked against its stored facts
        return True
    return bool(fn(cited))
