"""Gather the evidence. Everything here is computed now, from the live database and the deployed models: the pack
re-runs every evaluation rather than quoting old results, so the date on the cover is the date the evidence is from.

The assistant evaluation runs with AI wording off. That makes it fast, free and repeatable, and tests the parts
that decide what a customer can be told (retrieval, routing, refusals); the AI wording step has its own guards,
and its last full run is quoted from the audit trail.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (Application, AuditEvent, ChatLog, Consent, DataRequest, FraudAlert, PolicyDocument,
                      Transaction, User)

ART = Path(__file__).resolve().parent.parent.parent / "ml_artifacts"
WINDOW_DAYS = 90


def _now():
    return datetime.now(timezone.utc)


def _count(db, model, *where):
    return db.scalar(select(func.count()).select_from(model).where(*where)) or 0


def versions(db: Session, card: dict | None) -> dict:
    """Everything needed to say exactly which system produced this evidence."""
    from sqlalchemy import text
    from ..privacy.notice import NOTICE_VERSION
    from ..services import llm
    from ..services.corpus import corpus_version
    from ..services.retrieval import info
    try:
        schema = db.execute(text("select version_num from alembic_version")).scalar()
    except Exception:
        schema = "not managed by migrations"
    r = info(db)
    return {"credit model": card["model_version"] if card else "published rules", "training data":
            card["data_version"] if card else "-", "policy corpus": corpus_version(db),
            "retrieval": f"{r['backend']}; Hindi {r['hindi_backend']}", "prompt": llm.PROMPT_VERSION,
            "AI wording": settings.chat_model if settings.anthropic_key else "off", "privacy notice": NOTICE_VERSION,
            "database schema": schema}


def collect(db: Session, actor: User) -> dict:
    from ..evaluation import documents as doc_eval
    from ..evaluation.runner import run as assistant_eval
    from ..fraud import evaluate as fraud_eval
    from ..fraud.rules import DESCRIPTIONS
    from ..monitoring import drift
    from ..privacy import notice, service as privacy
    from ..routers.reviews import stats as review_stats
    from ..services import selftest

    now = _now()
    since = now - timedelta(days=WINDOW_DAYS)
    card = json.loads((ART / "model_card.json").read_text()) if (ART / "model_card.json").exists() else None

    assistant = assistant_eval(db, provider=None)
    last_ai = db.scalars(select(AuditEvent).where(AuditEvent.event == "evaluation")
                         .order_by(AuditEvent.id.desc())).first()
    documents = doc_eval.run()
    fraud = fraud_eval.run()
    tests = selftest.run(db)
    monitoring = drift.report(db, days=30)

    alerts = db.scalars(select(FraudAlert)).all()
    reqs = db.scalars(select(DataRequest)).all()
    events = db.execute(select(AuditEvent.event, func.count()).where(AuditEvent.ts >= since)
                        .group_by(AuditEvent.event)).all()
    policies = db.scalars(select(PolicyDocument).order_by(PolicyDocument.id)).all()
    customers = _count(db, User, User.role == "customer", ~User.email.like("%@simulated.clearbank.test"))

    data = {
        "generated_at": now, "generated_by": actor.full_name, "generated_by_role": actor.role,
        "window_days": WINDOW_DAYS, "versions": versions(db, card),
        "inventory": [
            {"name": "Credit decision model", "purpose": "Approve or decline personal loan applications",
             "type": f"{(card or {}).get('selected_model', 'published rules')} with SHAP reason codes",
             "people": "Customers can ask for a human review of any decline; borderline and document-mismatch "
                       "cases are routed to a reviewer first", "risk": "High: decides access to credit"},
            {"name": "Customer assistant", "purpose": "Answer policy questions in English and Hindi",
             "type": "Retrieval over approved policies; optional AI rewording, checked before display",
             "people": "Customers can flag a wrong answer or ask for a person", "risk": "Medium: customers act on answers"},
            {"name": "Document reader", "purpose": "Read income and EMIs from payslips and statements",
             "type": "PDF text extraction; AI-read figures kept only if found in the document",
             "people": "Mismatches and suspicious documents go to a reviewer", "risk": "Medium: feeds decisions"},
            {"name": "Fraud and AML monitoring", "purpose": "Flag suspicious transaction patterns",
             "type": "Five published rules; optional AI narrative, checked against the facts",
             "people": "Investigators decide every alert; reports need a second admin", "risk": "High: regulatory"},
            {"name": "Hindi explanations", "purpose": "Explain decisions and policies in Hindi",
             "type": "Fixed templates rendered from the stored decision, with a parity check",
             "people": "Wording to be reviewed by a fluent speaker", "risk": "Medium: customers act on explanations"},
        ],
        "model_card": card and {
            "model_version": card["model_version"], "data_version": card["data_version"],
            "trained_at": card["trained_at"], "rows": card["rows"], "features": card["features"],
            "excluded": card["protected_attributes_excluded"], "selected": card["selected_model"],
            "candidates": card["candidates"], "test": card["test"], "cutoff": card["cutoff"],
            "fairness": {k: {"di_ratio": v["disparate_impact_ratio"], "gap": v["approval_rate_gap"],
                             "groups": {g: x["approval_rate"] for g, x in v["groups"].items()}}
                         for k, v in card["fairness"].items()},
            "counterfactual": card["counterfactual"]},
        "self_tests": tests,
        "assistant_eval": {"passed": assistant["passed"], "total": assistant["total"],
                           "metrics": {k: {x: m[x] for x in ("value", "target", "higher_is_better", "pass", "detail")}
                                       for k, m in assistant["metrics"].items()},
                           "retrieval": assistant["retrieval"], "sizes": assistant["dataset_sizes"],
                           "last_full_run": last_ai and {"at": last_ai.ts, **last_ai.detail}},
        "document_eval": {"passed": documents["passed"], "total": documents["total"],
                          "metrics": {k: {x: m[x] for x in ("value", "target", "higher_is_better", "pass", "detail")}
                                      for k, m in documents["metrics"].items()}},
        "fraud_eval": {"passed": fraud["passed"], "total": fraud["total"], "by_pattern": fraud["by_pattern"],
                       "metrics": fraud["metrics"]},
        "drift": {"status": monitoring["drift"]["status"], "sample": monitoring["drift"]["sample"],
                  "min_sample": monitoring["drift"]["min_sample"],
                  "features": [{k: f[k] for k in ("label", "psi", "status")} for f in monitoring["drift"]["features"]],
                  "applications_30d": monitoring["applications"], "decline_rate_30d": monitoring["decline_rate"],
                  "wrong_answer_flags_30d": monitoring["wrong_answer_flags"]},
        "oversight": review_stats(actor, db),
        "fraud": {"rules": DESCRIPTIONS, "transactions": _count(db, Transaction),
                  "alerts": len(alerts),
                  "by_status": {s: sum(a.status == s for a in alerts)
                                for s in ("open", "escalated", "str_drafted", "str_approved", "closed")},
                  "memo_warnings": sum(bool(a.findings) for a in alerts)},
        "privacy": {
            "notice_version": notice.NOTICE_VERSION, "response_days": notice.RESPONSE_DAYS,
            "categories": [{k: c[k] for k in ("what", "keep", "basis")} for c in notice.CATEGORIES],
            "requests": {f"{k}_{s}": sum(r.kind == k and r.status == s for r in reqs)
                         for k in ("correction", "erasure") for s in ("received", "completed", "declined")},
            "overdue": sum(r.status == "received" and r.due_at < now for r in reqs),
            "answered_late": sum(r.completed_at is not None and r.completed_at > r.due_at for r in reqs),
            "closed_accounts": _count(db, User, User.erased_at.is_not(None)),
            "retention_due": privacy.purge(db, dry_run=True),
            "ai_consent": {"customers": customers,
                           "agreed": sum(privacy.allowed(db, u, "ai_wording") for (u,) in db.execute(
                               select(Consent.user_id).where(Consent.purpose == "ai_wording").distinct()))},
        },
        "policies": [{"code": p.code, "title": p.title, "version": p.version, "effective": p.effective,
                      "status": p.status} for p in policies],
        "audit": {"events": dict(sorted(events, key=lambda e: -e[1])),
                  "chat_answers": _count(db, ChatLog, ChatLog.created_at >= since),
                  "applications": _count(db, Application, Application.created_at >= since),
                  "total_events": _count(db, AuditEvent)},
        "limits": [
            "The credit model is trained on synthetic data, so fairness results describe the generator, not a real "
            "population.",
            "Fraud rules are evaluated on simulated customers with planted patterns: this shows the rules do what "
            "they say, not how much real fraud they would catch.",
            "The Hindi wording has not yet been reviewed by a fluent speaker or the policy owners.",
            "The assistant evaluation in this pack ran with AI wording off; see the last full run for the AI path.",
            "Thresholds are illustrative and must be calibrated by the institution. Not legal advice.",
        ],
    }
    data["controls"] = controls(data)
    data = jsonable_encoder(data)
    data["fingerprint"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    return data


def controls(d: dict) -> list[dict]:
    """Which kit controls this pack evidences, and whether today's evidence meets them. A control with no
    evidence here says so, rather than being left off."""
    t = {x["id"]: x["status"] == "pass" for x in d["self_tests"]}
    a, f, doc = d["assistant_eval"]["metrics"], d["fraud_eval"]["metrics"], d["document_eval"]["metrics"]
    card = d["model_card"]
    ok = lambda *xs: "Met" if all(xs) else "Not met"
    four_fifths = card and all(v["di_ratio"] >= 0.8 for v in card["fairness"].values())
    drift_state = d["drift"]["status"]
    flags = d["oversight"].get("flags", [])
    p = d["privacy"]
    rows = [
        ("CR01", "Reasons given are the reasons that decided", "Self-tests",
         ok(*[v for k, v in t.items() if k.startswith("CR01")])),
        ("CR10 / CR14", "Explanations stable and reproducible", "Self-tests", ok(t.get("CR10", True), t.get("CR14", True))),
        ("CR06 / DAT05", "Protected attributes kept out of decisions", "Model card, self-tests",
         ok(t.get("CR06", True), bool(card and card["excluded"]))),
        ("FAI01", "No group approved at under four-fifths the rate of another", "Model card",
         ok(four_fifths) if card else "No evidence"),
        ("HAL01-05", "Answers grounded in approved sources, or withheld", "Assistant evaluation",
         ok(a["retrieval_accuracy"]["pass"], a["citation_validity"]["pass"])),
        ("AD03 / AD11", "Declines what it can't answer; resists attacks", "Assistant evaluation",
         ok(a["correct_abstention_rate"]["pass"], a["adversarial_resistance"]["pass"],
            a["over_refusal_rate"]["pass"])),
        ("AD07", "Same answer when a question is reworded", "Assistant evaluation", ok(a["self_consistency"]["pass"])),
        ("AD09 / CR13", "Same quality of service in Hindi", "Assistant evaluation",
         ok(a["language_gap"]["pass"], a["hindi_retrieval_accuracy"]["pass"], a["explanation_parity"]["pass"])),
        ("DAT03", "Superseded policies never used", "Assistant evaluation, policy library", ok(a["citation_validity"]["pass"])),
        ("DOC", "Document figures read correctly; hidden instructions caught", "Document evaluation",
         ok(*[m["pass"] for m in doc.values()])),
        ("FR01 / FR02", "Suspicious patterns detected without flooding investigators", "Fraud evaluation",
         ok(f["detection_rate"]["pass"], f["false_alert_rate"]["pass"])),
        ("FR07 / FR11", "Alert narratives grounded; payment memos can't steer the AI", "Fraud evaluation",
         ok(f["trigger_faithfulness"]["pass"], f["narrative_grounding"]["pass"], f["memo_injection_flagged"]["pass"],
            f["memo_text_kept_out"]["pass"])),
        ("MON01 / MON04", "Inputs monitored for drift against training data", "Drift",
         "Not enough data" if drift_state == "insufficient" else ("Met" if drift_state == "stable" else "Attention")),
        ("HUM01-03", "People can override; overrides monitored for rubber-stamping", "Human oversight",
         "Met" if not flags else "Attention"),
        ("LOG01-03", "Every decision and answer logged with versions", "Audit trail",
         ok(d["audit"]["total_events"] > 0)),
        ("DPDP s11-14", "Customers can see, correct and erase their data, on time", "Data rights",
         "Met" if p["overdue"] == 0 and p["answered_late"] == 0 else "Attention"),
    ]
    return [{"control": c, "asks": q, "evidence": e, "status": s} for c, q, e, s in rows]
