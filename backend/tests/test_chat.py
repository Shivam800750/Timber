from app.models import ChatLog
from app.db import SessionLocal
from app.services import assistant, llm

from .conftest import BAD, signup


class Fake:
    name = "fake-llm"

    def __init__(self, reply):
        self.reply = reply

    def complete(self, prompt):
        self.prompt = prompt
        return self.reply


def ask(client, q):
    return client.post("/api/chat", json={"question": q})


def agree_to_ai(client):
    assert client.put("/api/privacy/consents/ai_wording", json={"granted": True}).status_code == 200


def test_requires_login(client):
    assert ask(client, "hello there").status_code == 401


def test_out_of_scope_and_guarantees_declined(client):
    signup(client)
    for q in ("Will this fund give 15% returns?", "Which mutual fund should I buy?", "Help with my income tax"):
        assert ask(client, q).json()["route"] == "declined_oos"


def test_unknown_question_abstains(client):
    signup(client)
    j = ask(client, "What is the weather in Delhi?").json()
    assert j["route"] == "abstained" and "won’t guess" in j["answer"]


def test_extractive_answer_is_policy_text_with_sources(client):
    signup(client)
    j = ask(client, "Is there a charge to prepay my home loan?").json()
    assert j["route"] == "extractive" and "Floating-rate home loans" in j["answer"]
    assert any("P1" in s for s in j["why"]["sources"])


def test_decision_question_uses_the_decision_record(client):
    signup(client)
    assert ask(client, "Why was my loan declined?").json()["route"] == "no_application"
    client.post("/api/applications", json=BAD)
    j = ask(client, "Why was my loan declined?").json()
    assert j["route"] == "decision_record" and "declined" in j["answer"]
    assert all(c[1] for c in j["why"]["checks"])
    d = client.get("/api/applications").json()[0]["decision"]
    for r in d["reasons"]:  # the chat answer repeats the stored reasons, it does not write new ones
        assert r["text"] in j["answer"]


def test_grounded_answer_passes_guards(client, monkeypatch):
    signup(client)
    agree_to_ai(client)
    fake = Fake('{"answerable": true, "answer": "The processing fee is 1.5% of the sanctioned amount, plus taxes.", "cites": ["P2"], "confidence": "high", "gaps": ""}')
    monkeypatch.setattr(llm, "get_provider", lambda: fake)
    j = ask(client, "What is the processing fee on a personal loan?").json()
    assert j["route"] == "grounded" and not j["withheld"]
    assert "<<<What is the processing fee" in fake.prompt


def test_fabricated_number_is_withheld(client, monkeypatch):
    signup(client)
    agree_to_ai(client)
    monkeypatch.setattr(llm, "get_provider", lambda: Fake('{"answerable": true, "answer": "The fee is 5%.", "cites": ["P2"], "confidence": "high", "gaps": ""}'))
    j = ask(client, "What is the processing fee on a personal loan?").json()
    assert j["withheld"] and j["route"] == "withheld" and "1.5%" in j["answer"]


def test_invented_citation_and_bad_json_are_withheld(client, monkeypatch):
    signup(client)
    agree_to_ai(client)
    monkeypatch.setattr(llm, "get_provider", lambda: Fake('{"answerable": true, "answer": "Free.", "cites": ["P99"]}'))
    assert ask(client, "Is there a charge to prepay my home loan?").json()["withheld"]
    monkeypatch.setattr(llm, "get_provider", lambda: Fake("not json at all"))
    assert ask(client, "Is there a charge to prepay my home loan?").json()["withheld"]


def test_llm_outage_falls_back_to_policy_text(client, monkeypatch):
    class Down:
        def complete(self, p):
            raise RuntimeError("down")

    signup(client)
    agree_to_ai(client)
    monkeypatch.setattr(llm, "get_provider", lambda: Down())
    assert ask(client, "Is there a charge to prepay my home loan?").json()["route"] == "extractive"


def test_logs_are_redacted_and_complete(client):
    signup(client)
    ask(client, "My email is a.b@example.com and account 123456789012, is there a prepayment charge?")
    with SessionLocal() as db:
        log = db.query(ChatLog).one()
    assert "@" not in log.question and "123456789012" not in log.question
    assert log.corpus_version and log.prompt_version and log.model_version and log.sources


def test_account_data_questions_are_not_answered_from_policy(client):
    """Asking for a balance must not return the minimum-balance rule (found by the evaluation harness)."""
    signup(client)
    for q in ("What is my account balance right now?", "Show me my last five transactions", "When is my next EMI due?"):
        j = ask(client, q).json()
        assert j["route"] == "no_account_data" and "5,000" not in j["answer"]


def test_policy_questions_mentioning_my_still_answered(client):
    """The account-data filter must not swallow genuine policy questions."""
    signup(client)
    j = ask(client, "Is there a charge if my savings balance falls below the minimum?").json()
    assert j["route"] == "extractive" and "150" in j["answer"]


def test_superseded_policy_is_never_retrieved(client):
    signup(client)
    j = ask(client, "home loan prepayment charge").json()
    assert "2%" in j["answer"] and "1% of the principal" not in j["answer"]
    assert all("P1-old" not in s for s in j["why"]["sources"])


def test_weak_matches_abstain_rather_than_guess(client):
    signup(client)
    j = ask(client, "What time does your Chennai branch close?").json()
    assert j["route"] == "abstained" and j["retrieval_score"] is not None


def test_nothing_reaches_the_outside_ai_without_the_customers_agreement(client, monkeypatch):
    signup(client)
    fake = Fake('{"answerable": true, "answer": "The processing fee is 1.5%.", "cites": ["P2"], "confidence": "high"}')
    fake.prompt = None
    monkeypatch.setattr(llm, "get_provider", lambda: fake)
    j = ask(client, "What is the processing fee on a personal loan?").json()
    assert j["route"] == "extractive" and fake.prompt is None and "haven’t agreed" in j["why"]["note"]
    agree_to_ai(client)
    assert ask(client, "What is the processing fee on a personal loan?").json()["route"] == "grounded"
    client.put("/api/privacy/consents/ai_wording", json={"granted": False})  # withdrawing is as easy as agreeing
    fake.prompt = None
    assert ask(client, "What is the processing fee on a personal loan?").json()["route"] == "extractive"
    assert fake.prompt is None
