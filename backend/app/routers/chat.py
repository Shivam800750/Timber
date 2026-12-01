from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from ..models import ChatLog, User
from ..schemas import ChatIn
from ..services import audit, assistant, llm, ratelimit
from ..services.corpus import corpus_version

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("")
def ask(body: ChatIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not ratelimit.allow(f"chat:{user.id}", limit=20):
        raise HTTPException(429, "You’re asking quickly. Please wait a moment")
    from ..privacy.service import allowed
    provider = llm.get_provider()
    off = "ai_off"
    if provider and not allowed(db, user.id, "ai_wording"):
        provider, off = None, "ai_no_consent"  # nothing leaves the bank without the customer's say-so (DPDP s6)
    res = assistant.answer(db, user.id, body.question, provider, body.lang, off_reason=off)
    log = ChatLog(user_id=user.id, question=audit.redact(body.question), route=res["route"], answer=res["answer"],
                  sources=res["why"]["sources"], checks=res["why"]["checks"], withheld=res["withheld"],
                  model_version=res["model"],
                  prompt_version=llm.PROMPT_VERSION + ("-hi" if res["lang"] == "hi" else ""), corpus_version=corpus_version(db))
    db.add(log)
    db.commit()
    audit.record(db, user.id, "chat", {"chat_log_id": log.id, "route": res["route"], "withheld": res["withheld"],
                                       "documents": res["doc_ids"], "retrieval_score": res["retrieval_score"],
                                       "lang": res["lang"]})
    return {"id": log.id, "answer": res["answer"], "route": res["route"], "withheld": res["withheld"],
            "retrieval_score": res["retrieval_score"], "sources": res["doc_ids"], "why": res["why"],
            "lang": res["lang"]}
