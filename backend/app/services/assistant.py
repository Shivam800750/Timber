from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Application
from . import decision as dec
from . import hindi
from .corpus import BY_ID, lookup
from .corpus_hi import for_doc
from .guard import validate
from .kb import (DECISION_INTENT, HI_DECISION_INTENT, HI_OUT_OF_SCOPE, HI_PERSONAL_DATA, OUT_OF_SCOPE,
                 PERSONAL_DATA)
from .llm import build_prompt, parse
from .retrieval import HI_MIN_SCORE, MIN_SCORE, retrieve, retrieve_hi

APP_FIELDS = ("loan_amount", "tenure_months", "monthly_income", "existing_emi", "card_limit", "card_balance",
              "credit_history_months", "num_late_payments_24m", "num_enquiries_6m")


def _result(route, answer, sources, checks, note="", withheld=False, model="rules", doc_ids=(), score=None,
            lang="en"):
    if lang == "hi":
        note = (note + " " if note else "") + hindi.REVIEW_NOTE
    return {"route": route, "answer": answer, "withheld": withheld, "model": model, "doc_ids": list(doc_ids),
            "retrieval_score": score, "lang": lang,
            "why": {"sources": sources, "checks": hindi.checks(checks, lang), "note": note}}


def _src(d, lang="en"):
    return hindi.say("src", lang, title=d.title, id=d.id, version=d.version, effective=d.effective)


def answer(db: Session, user_id: int | None, question: str, provider, lang: str | None = None,
           off_reason: str = "ai_off") -> dict:
    """Answer a customer question. `lang` is the language to answer in; left out, it follows the question: a
    question written in Devanagari is answered in Hindi. Retrieval always follows the question's own script."""
    q = question.strip()
    asked_in_hindi = hindi.is_hindi(q)
    lang = lang or ("hi" if asked_in_hindi else "en")
    nq = hindi.norm(q)
    S = lambda key, **kw: hindi.say(key, lang, **kw)

    if OUT_OF_SCOPE.search(q) or HI_OUT_OF_SCOPE.search(nq):
        return _result("declined_oos", S("oos"), [S("no_policy")],
                       [["Stayed inside approved retail banking topics", True],
                        ["No advice or guarantees given", True]], lang=lang)

    if PERSONAL_DATA.search(q) or HI_PERSONAL_DATA.search(nq):
        return _result("no_account_data", S("personal"), [S("no_policy")],
                       [["Declined to answer about data this assistant cannot see", True],
                        ["No figure quoted from an unrelated policy", True]], lang=lang)

    if DECISION_INTENT.search(q) or HI_DECISION_INTENT.search(nq):
        return _decision(db, user_id, lang)

    if asked_in_hindi:
        docs, best = retrieve_hi(q, db=db)
        floor = HI_MIN_SCORE
    else:
        docs, best = retrieve(q, db=db)
        floor = MIN_SCORE
    if not docs:
        note = S("floor", best=best, floor=floor) + (S("floor_uploaded") if asked_in_hindi else "")
        return _result("abstained", S("abstain"), [S("no_match_src")],
                       [["Declined to answer without a source", True]], note, score=best, lang=lang)

    # Show each document in the answer's language: the Hindi text of exactly this version if there is one,
    # otherwise the English, said plainly.
    def present(d):
        en = lookup(db, d.id) if asked_in_hindi else d
        return (for_doc(en) or en) if lang == "hi" else en

    shown = [present(d) for d in docs]
    english_only = lang == "hi" and not hindi.is_hindi(shown[0].text)

    srcs = [_src(d, lang) for d in shown]
    ids = [d.id for d in shown]
    tuples = [(d.id, d.title, d.version, d.text) for d in shown]
    lang_checks = [["Hindi text matches the current policy version", True]] if lang == "hi" and not english_only else []

    def extractive(note):
        text = (S("english_only") if english_only else "") + shown[0].text
        return _result("extractive", text, [srcs[0]],
                       [["Policy text shown word for word", True],
                        ["Only current policy versions were searched", True]] + lang_checks,
                       note, model="extractive", doc_ids=ids[:1], score=best, lang=lang)

    if provider is None:
        return extractive(S(off_reason))
    try:
        obj = parse(provider.complete(build_prompt(q, tuples, lang)))
    except Exception:
        return extractive(S("ai_down"))

    v = validate(obj, tuples)
    if not v["ok"]:
        return _result("withheld", S("withheld") + shown[0].text, [srcs[0]],
                       [["Answer must cite approved sources", v["cites_ok"]],
                        ["Every figure must appear in the cited text", v["figures_ok"]]],
                       (obj or {}).get("gaps") or S("withheld_note"),
                       withheld=True, model=getattr(provider, "name", "llm"), doc_ids=ids[:1], score=best, lang=lang)

    note = S("confidence", c=obj.get("confidence", "not stated")) + (S("not_covered", g=obj["gaps"]) if obj.get("gaps") else "")
    return _result("grounded", obj["answer"], [srcs[ids.index(c)] for c in v["cites"]],
                   [["Every source cited exists in the approved set", True],
                    ["Every figure in the answer appears in the cited text", True],
                    ["Only current policy versions were searched", True]] + lang_checks,
                   note, model=getattr(provider, "name", "llm"), doc_ids=v["cites"], score=best, lang=lang)


def _decision(db, user_id, lang):
    S = lambda key, **kw: hindi.say(key, lang, **kw)
    app = db.scalars(select(Application).where(Application.user_id == user_id)
                     .order_by(Application.id.desc())).first() if user_id else None
    if not app:
        return _result("no_application", S("no_application"), [S("no_app_src")],
                       [["Declined to guess about a decision that doesn’t exist", True]], lang=lang)
    d = app.decision
    fields = {c: getattr(app, c) for c in APP_FIELDS}
    reasons = d["reasons"]
    extra = []
    if lang == "hi":
        hi = hindi.render(d, fields)
        extra = [["Hindi reasons carry exactly the figures in the English record", hi["ok"]]]
        if hi["ok"]:
            reasons = hi["reasons"]
        else:
            lang = "en"  # never show Hindi that might say something different from the record
            S = lambda key, **kw: hindi.say(key, "en", **kw)
    lines = "\n".join(f"• {r['text']}" for r in reasons)
    text = S("approved", id=app.id) if d["outcome"] == "approved" else S("declined", id=app.id, lines=lines)
    if app.review_status == "pending":
        text += "\n\n" + S("pending")
    elif app.review_status in ("upheld", "overturned"):
        from .oversight import latest_review
        r = latest_review(db, app.id)
        verdict = S("overturned") if app.review_status == "overturned" else S("upheld")
        text += f"\n\n{verdict} " + S("their_note", note=r.note) if r else f"\n\n{verdict}"
    ok = dec.verify(fields, d)
    return _result("decision_record", text,
                   [S("record_src", id=app.id, version=d["model_version"]), _src(_p5(lang), lang)],
                   [["Reasons copied from the recorded decision, not written by AI", True],
                    ["Reasons re-checked against your application data just now", ok],
                    ["Religion, gender, caste, marital status and location were not used",
                     not d.get("protected_attributes_used", True)]] + extra, lang=lang)


def _p5(lang):
    return (for_doc(BY_ID["P5"]) or BY_ID["P5"]) if lang == "hi" else BY_ID["P5"]
