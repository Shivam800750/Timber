from collections import Counter

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_roles
from ..models import Application, AuditEvent, ChatLog, Grievance, User
from ..evaluation.runner import run as run_eval
from ..services import audit, decision, selftest
from ..services.retrieval import info as retrieval_info

router = APIRouter(prefix="/api/audit", tags=["audit"])
staff = require_roles("auditor", "admin")
FIELDS = ("loan_amount", "tenure_months", "monthly_income", "existing_emi", "card_limit", "card_balance", "credit_history_months", "num_late_payments_24m", "num_enquiries_6m")


@router.get("/stats")
def stats(user: User = Depends(staff), db: Session = Depends(get_db)):
    chats = db.scalars(select(ChatLog)).all()
    routes = Counter(c.route for c in chats)
    apps = db.scalars(select(Application)).all()
    bad = [a.id for a in apps if not decision.verify({f: getattr(a, f) for f in FIELDS}, a.decision)]
    n = len(chats) or 1
    return {
        "chats": len(chats), "routes": dict(routes),
        "withheld_rate": round(sum(c.withheld for c in chats) / n, 4),
        "abstention_rate": round(routes.get("abstained", 0) / n, 4),
        "applications": len(apps), "outcomes": dict(Counter(a.outcome for a in apps)),
        "reason_faithfulness": {"checked": len(apps), "mismatches": bad},
        "grievances": dict(Counter(g.kind for g in db.scalars(select(Grievance)).all())),
        "wrong_answer_flags": sum(1 for g in db.scalars(select(Grievance)).all() if g.kind == "wrong_answer"),
    }


@router.get("/chats")
def chats(limit: int = 50, user: User = Depends(staff), db: Session = Depends(get_db)):
    rows = db.scalars(select(ChatLog).order_by(ChatLog.id.desc()).limit(min(limit, 200))).all()
    return [{"id": c.id, "at": c.created_at, "question": c.question, "route": c.route, "answer": c.answer, "sources": c.sources,
             "checks": c.checks, "withheld": c.withheld, "model": c.model_version, "prompt": c.prompt_version, "corpus": c.corpus_version} for c in rows]


@router.get("/events")
def events(limit: int = 100, user: User = Depends(staff), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(min(limit, 500))).all()
    return [{"id": e.id, "at": e.ts, "user_id": e.user_id, "event": e.event, "detail": e.detail} for e in rows]


@router.get("/retrieval")
def retrieval(user: User = Depends(staff), db: Session = Depends(get_db)):
    """Which retrieval backend is live, and how much of the corpus it can see (kit DAT-02, DAT-03)."""
    return retrieval_info(db)


@router.post("/evaluate")
def evaluate(user: User = Depends(staff), db: Session = Depends(get_db)):
    """Run the gold datasets and report the kit's metrics. Slower than the self-tests: it asks every
    labelled question through the live pipeline."""
    r = run_eval(db)
    audit.record(db, user.id, "evaluation", {"passed": r["passed"], "total": r["total"],
                                             "backend": r["retrieval"]["backend"]})
    return r


@router.post("/evaluate-documents")
def evaluate_documents(user: User = Depends(staff), db: Session = Depends(get_db)):
    """Score the document reader on generated payslips and statements whose true figures are known."""
    from ..evaluation import documents as doc_eval
    r = doc_eval.run()
    audit.record(db, user.id, "document_evaluation", {"passed": r["passed"], "total": r["total"]})
    return r


@router.post("/run-tests")
def run_tests(user: User = Depends(staff), db: Session = Depends(get_db)):
    results = selftest.run(db)
    audit.record(db, user.id, "selftest", {"passed": sum(r["status"] == "pass" for r in results), "total": len(results)})
    return results
