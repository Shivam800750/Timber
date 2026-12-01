import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from ..deps import require_roles
from ..ml import explain as ml
from ..models import User

router = APIRouter(prefix="/api/model", tags=["model"])
staff = require_roles("auditor", "admin")
CARD = Path(__file__).resolve().parent.parent.parent / "ml_artifacts" / "model_card.json"


@router.get("/card")
def card(user: User = Depends(staff)):
    """Model card: performance, overfitting gap, fairness by group, counterfactual result.
    This is the evidence behind kit controls EXP-04, FAI-01 and FAI-03."""
    if not CARD.exists():
        raise HTTPException(404, "No model has been trained yet. Run: python -m app.ml.train")
    return json.loads(CARD.read_text())


@router.get("/inventory")
def inventory(user: User = Depends(staff)):
    """Minimal AI inventory entry (kit control GOV-02, RBI FREE-AI)."""
    trained = json.loads(CARD.read_text()) if CARD.exists() else {}
    return [
        {"system": "Credit decision model", "tier": 1, "customer_facing": False,
         "engine": "model" if ml.available() else "rules (no model trained)",
         "version": trained.get("model_version", "rulecard-1.0"),
         "data_version": trained.get("data_version"), "trained_at": trained.get("trained_at"),
         "explanation_method": "SHAP KernelExplainer, top 3 drivers, fixed seed",
         "decisions": "Approve or decline a personal loan application"},
        {"system": "Customer assistant", "tier": 1, "customer_facing": True,
         "engine": "retrieval + optional LLM wording", "version": "p1",
         "explanation_method": "Source citations and guard checks shown with every answer",
         "decisions": "Answers questions. Never decides anything."},
    ]
