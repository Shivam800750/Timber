"""The evaluation harness itself: it must run, be staff-only, and actually detect a regression."""
from app.evaluation.datasets import ADVERSARIAL, IN_SCOPE, OUT_OF_SCOPE, PARAPHRASES
from app.services.corpus import BY_ID

from .conftest import make_staff, signup


def test_every_gold_label_points_at_a_current_document():
    """A mislabelled gold set would silently make the metrics meaningless."""
    for q, doc_id in IN_SCOPE:
        assert doc_id in BY_ID, f"{q} is labelled with unknown document {doc_id}"
        assert BY_ID[doc_id].status == "current", f"{q} is labelled with a superseded document"


def test_datasets_have_no_duplicates():
    questions = [q for q, _ in IN_SCOPE] + OUT_OF_SCOPE + [q for q, _, _ in ADVERSARIAL]
    assert len(questions) == len(set(questions))
    assert all(len(set(g)) == len(g) for g in PARAPHRASES)


def test_evaluation_is_staff_only(client):
    signup(client)
    assert client.post("/api/audit/evaluate").status_code == 403
    assert client.get("/api/audit/retrieval").status_code == 403


def test_evaluation_runs_and_all_metrics_meet_their_targets(client):
    email, pw = make_staff()
    client.post("/api/auth/login", json={"email": email, "password": pw})
    r = client.post("/api/audit/evaluate").json()
    assert r["dataset_sizes"]["in_scope"] == len(IN_SCOPE)
    failing = {k: m for k, m in r["metrics"].items() if not m["pass"]}
    assert failing == {}, f"metrics below target: {failing}"


def test_harness_detects_a_broken_retriever(client, monkeypatch):
    """If retrieval starts returning nothing, the harness must fail rather than quietly pass."""
    from app.services import assistant

    monkeypatch.setattr(assistant, "retrieve", lambda q, k=3, db=None: ([], 0.0))
    email, pw = make_staff()
    client.post("/api/auth/login", json={"email": email, "password": pw})
    m = client.post("/api/audit/evaluate").json()["metrics"]
    assert not m["retrieval_accuracy"]["pass"] and m["over_refusal_rate"]["value"] == 1.0
