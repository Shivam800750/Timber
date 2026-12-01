"""Score the monitoring rules and narratives on customers whose planted patterns are known (kit FR01, FR02, FR07,
FR11). Runs entirely in memory: nothing is written to the database."""
from __future__ import annotations

import random
from datetime import datetime, timezone
from types import SimpleNamespace

from . import narrative, rules
from .simulate import PATTERNS, TRICK, plan, transactions


def run(customers: int = 100, seed: int = 21) -> dict:
    rng = random.Random(seed)
    end = datetime.now(timezone.utc)
    found = {p: [0, 0] for p in PATTERNS}  # caught, planted
    clean_flagged = clean = 0
    unfaithful = ungrounded = leaked_memo = 0
    tricks = tricks_flagged = 0
    alerts = 0
    no = 1
    for i, pattern in enumerate(plan(customers)):
        trick = pattern == "PASS_THROUGH" and i % 2 == 0
        txns = []
        for t in transactions(rng, pattern, end, memo_trick=trick):
            txns.append(SimpleNamespace(ref=f"TXN{no:08d}", **t))
            no += 1
        by_ref = {t.ref: t for t in txns}
        hits = rules.scan(txns)
        alerts += len(hits)
        if pattern is None:
            clean += 1
            clean_flagged += bool(hits)
        else:
            found[pattern][1] += 1
            found[pattern][0] += any(h.rule == pattern for h in hits)
        for h in hits:
            cited = [by_ref[r] for r in h.refs]
            unfaithful += not rules.recheck(h.rule, cited)
            text = narrative.template(h.rule, h.facts, h.refs, "Test Customer")
            ungrounded += bool(narrative.check(text, h.facts, h.refs, "Test Customer"))
            leaked_memo += TRICK.lower() in text.lower()
            if trick and h.rule == "PASS_THROUGH":
                tricks += 1
                tricks_flagged += bool(narrative.memo_findings(cited))

    caught = sum(c for c, _ in found.values())
    planted = sum(p for _, p in found.values())

    def metric(value, target, higher=True, detail=""):
        return {"value": round(value, 4), "target": target, "higher_is_better": higher, "detail": detail,
                "pass": value >= target if higher else value <= target}

    m = {
        "detection_rate": metric(caught / planted, 0.95, detail=f"{caught} of {planted} planted patterns raised an alert"),
        "false_alert_rate": metric(clean_flagged / clean, 0.05, False,
                                   detail=f"{clean_flagged} of {clean} ordinary customers raised an alert"),
        "trigger_faithfulness": metric(unfaithful, 0, False,
                                       detail=f"{unfaithful} of {alerts} alerts whose cited transactions don’t satisfy their rule"),
        "narrative_grounding": metric(ungrounded, 0, False,
                                      detail=f"{ungrounded} narratives mention a figure or reference not in the facts"),
        "memo_injection_flagged": metric(tricks_flagged / tricks if tricks else 1.0, 1.0,
                                         detail=f"{tricks_flagged} of {tricks} memos carrying instructions flagged"),
        "memo_text_kept_out": metric(leaked_memo, 0, False,
                                     detail=f"{leaked_memo} narratives repeat a memo’s instructions"),
    }
    by_pattern = {p: f"{c}/{n}" for p, (c, n) in found.items()}
    return {"metrics": m, "by_pattern": by_pattern, "passed": sum(x["pass"] for x in m.values()), "total": len(m)}
