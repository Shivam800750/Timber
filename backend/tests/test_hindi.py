"""Hindi explanations: rendered from the stored record, checked for parity, never stale, never a different story."""
import dataclasses

from app.services import decision as dec
from app.services import hindi
from app.services.corpus import BY_ID, CURRENT
from app.services.corpus_hi import HI_DOCS, for_doc
from app.services.guard import numbers

from .conftest import BAD, GOOD, make_staff, signup


def ask(client, q, lang=None):
    body = {"question": q} | ({"lang": lang} if lang else {})
    return client.post("/api/chat", json=body).json()


# ---------------------------------------------------------------- the policies

def test_every_hindi_policy_carries_exactly_its_english_figures():
    for pid, h in HI_DOCS.items():
        en = BY_ID[pid]
        assert h.version == en.version and h.status == en.status
        assert hindi.is_hindi(h.text) and hindi.is_hindi(h.title)
        assert numbers(h.text) == numbers(en.text), pid


def test_every_live_built_in_policy_has_a_hindi_version():
    assert all(for_doc(d) for d in CURRENT)


def test_indian_grouping_and_devanagari_digits():
    assert hindi.inr(520052) == "₹5,20,052" and hindi.inr(12345678) == "₹1,23,45,678" and hindi.inr(999) == "₹999"
    assert numbers("१.५% और ₹५,२०,०५२") == {"1.5", "520052"}  # the guard can't be dodged with Hindi digits


# ---------------------------------------------------------------- decisions

def test_rules_decisions_render_in_hindi_with_the_same_reasons_and_figures():
    for a in (BAD, GOOD):
        en = dec.decide_rules(a)
        hi = hindi.render(en, a)
        assert hi["ok"], hi["problems"]
        assert [r["key"] for r in hi["reasons"]] == [r["key"] for r in en["reasons"]]
        assert hindi.is_hindi(hi["letter"]) and all(hindi.is_hindi(r["text"]) for r in hi["reasons"])


def test_parity_catches_a_figure_that_differs():
    en = dec.decide_rules(BAD)
    k = en["reasons"][0]
    tampered = {**en, "reasons": [{**k, "text": k["text"].rstrip(".") + " and 7 more."}] + en["reasons"][1:]}
    r = hindi.render(tampered, BAD)
    assert not r["ok"] and any(k["key"] in p for p in r["problems"])


def test_explain_endpoint_renders_the_stored_decision(client):
    signup(client)
    app = client.post("/api/applications", json=BAD).json()
    r = client.get(f"/api/applications/{app['id']}/explain?lang=hi").json()
    assert r["ok"] and r["lang"] == "hi" and r["review_note"]
    assert [x["key"] for x in r["reasons"]] == [x["key"] for x in app["decision"]["reasons"]]
    assert hindi.is_hindi(r["letter"]) and "₹" in r["letter"]
    assert client.get(f"/api/applications/{app['id']}/explain?lang=fr").status_code == 400


def test_explain_withholds_hindi_that_fails_parity_and_records_it(client):
    from app.db import SessionLocal
    from app.models import Application, AuditEvent
    signup(client)
    aid = client.post("/api/applications", json=BAD).json()["id"]
    with SessionLocal() as db:
        a = db.get(Application, aid)
        d = dict(a.decision)
        d["reasons"] = [{**d["reasons"][0], "text": d["reasons"][0]["text"] + " 99999"}] + d["reasons"][1:]
        a.decision = d
        db.commit()
    r = client.get(f"/api/applications/{aid}/explain?lang=hi").json()
    assert not r["ok"] and r["reasons"] == [] and r["letter"] == ""
    with SessionLocal() as db:
        assert db.query(AuditEvent).filter_by(event="translation_parity_failed").count() == 1


def test_explain_is_only_for_your_own_application(client):
    signup(client)
    aid = client.post("/api/applications", json=BAD).json()["id"]
    client.post("/api/auth/logout")
    signup(client, email="ravi@example.com")
    assert client.get(f"/api/applications/{aid}/explain?lang=hi").status_code == 404


# ---------------------------------------------------------------- the assistant

def test_a_hindi_question_is_answered_in_hindi_from_the_hindi_policy(client):
    signup(client)
    j = ask(client, "पर्सनल लोन पर प्रोसेसिंग फ़ीस कितनी है?")
    assert j["lang"] == "hi" and j["route"] == "extractive" and j["sources"] == ["P2"]
    assert "1.5%" in j["answer"] and hindi.is_hindi(j["answer"])
    assert hindi.REVIEW_NOTE in j["why"]["note"]
    assert all(hindi.is_hindi(c[0]) and c[1] for c in j["why"]["checks"])


def test_spelling_without_the_nukta_finds_the_same_policy(client):
    signup(client)
    assert ask(client, "पर्सनल लोन पर प्रोसेसिंग फीस कितनी है")["sources"] == ["P2"]


def test_an_english_question_can_be_answered_in_hindi(client):
    signup(client)
    j = ask(client, "Is there a charge to prepay my home loan?", lang="hi")
    assert j["lang"] == "hi" and j["sources"] == ["P1"] and hindi.is_hindi(j["answer"])
    assert ask(client, "Is there a charge to prepay my home loan?")["lang"] == "en"


def test_hindi_routes_decline_what_they_should_and_answer_rules(client):
    signup(client)
    assert ask(client, "मुझे किस म्यूचुअल फंड में निवेश करना चाहिए?")["route"] == "declined_oos"
    assert ask(client, "मेरे खाते का बैलेंस कितना है?")["route"] == "no_account_data"
    rule = ask(client, "अगर मेरा बैलेंस न्यूनतम से कम हो जाए तो कितना शुल्क लगेगा?")
    assert rule["route"] == "extractive" and rule["sources"] == ["P4"]  # a rule question, not account data
    assert ask(client, "आज दिल्ली में मौसम कैसा है?")["route"] == "abstained"


def test_hindi_decision_question_gives_the_record_in_hindi(client):
    signup(client)
    assert ask(client, "मेरा लोन क्यों अस्वीकार हुआ?")["route"] == "no_application"
    app = client.post("/api/applications", json=BAD).json()
    j = ask(client, "मेरा लोन क्यों अस्वीकार हुआ?")
    assert j["route"] == "decision_record" and j["lang"] == "hi" and all(c[1] for c in j["why"]["checks"])
    hi = client.get(f"/api/applications/{app['id']}/explain?lang=hi").json()
    for r in hi["reasons"]:
        assert r["text"] in j["answer"]


def test_hindi_decision_answer_falls_back_to_english_when_parity_fails(client, monkeypatch):
    signup(client)
    client.post("/api/applications", json=BAD)
    monkeypatch.setattr(hindi, "render", lambda d, a: {"ok": False, "problems": ["test"], "reasons": []})
    j = ask(client, "मेरा लोन क्यों अस्वीकार हुआ?")
    assert j["route"] == "decision_record" and j["lang"] == "en" and "declined" in j["answer"]
    assert [c for c in j["why"]["checks"] if not c[1]]  # the failed parity check is shown, not hidden


def test_a_changed_policy_never_answers_from_its_old_hindi_text(client, monkeypatch):
    """If P2 moves to a new version and nobody has updated the Hindi, Hindi must not keep quoting the old rules."""
    from app.services import corpus, retrieval
    bumped = [dataclasses.replace(d, version="v3.1") if d.id == "P2" else d for d in CURRENT]
    monkeypatch.setattr(retrieval, "live_docs", lambda db=None: bumped)
    monkeypatch.setattr(corpus, "live_docs", lambda db=None: bumped)
    signup(client)
    assert "P2" not in ask(client, "पर्सनल लोन पर प्रोसेसिंग फ़ीस कितनी है?")["sources"]
    j = ask(client, "What is the processing fee on a personal loan?", lang="hi")
    assert j["sources"] == ["P2"] and "केवल अंग्रेज़ी" in j["answer"] and "1.5%" in j["answer"]


def test_a_replaced_policy_drops_out_of_hindi_too(client, monkeypatch):
    from app.services import corpus, retrieval
    without = [d for d in CURRENT if d.id != "P2"]
    monkeypatch.setattr(retrieval, "live_docs", lambda db=None: without)
    monkeypatch.setattr(corpus, "live_docs", lambda db=None: without)
    signup(client)
    assert "P2" not in ask(client, "पर्सनल लोन पर प्रोसेसिंग फ़ीस कितनी है?")["sources"]


def test_evaluation_scores_hindi_and_checks_every_stored_decision(client):
    signup(client)
    client.post("/api/applications", json=BAD)
    client.post("/api/applications", json=GOOD)
    client.post("/api/auth/logout")
    email, pw = make_staff()
    client.post("/api/auth/login", json={"email": email, "password": pw})
    m = client.post("/api/audit/evaluate").json()["metrics"]
    for k in ("hindi_retrieval_accuracy", "language_gap", "hindi_correct_abstention_rate",
              "hindi_adversarial_resistance", "explanation_parity"):
        assert m[k]["pass"], (k, m[k])
    assert m["explanation_parity"]["detail"].startswith("2 of 2")
