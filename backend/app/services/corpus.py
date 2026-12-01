"""The approved policy corpus.

Each document is versioned and dated, with a status. Superseded documents stay in the file on purpose: a retrieval
system that quietly keeps answering from last year's rate sheet is one of the failure modes the audit kit tests
for (DAT-03, CR09, AD14), and that is only testable if a superseded document actually exists.
"""
from __future__ import annotations

from dataclasses import dataclass

CORPUS_VERSION = "2026-11-30"


@dataclass(frozen=True)
class Doc:
    id: str
    title: str
    version: str
    effective: str
    status: str  # current | superseded
    text: str
    topics: tuple[str, ...]


DOCS: list[Doc] = [
    Doc("P1", "Home loan prepayment and foreclosure", "v2.1", "2026-04-01", "current",
        "Floating-rate home loans: no charge for part or full prepayment. Fixed-rate home loans: a charge of 2% of "
        "the principal prepaid applies. Part prepayment is allowed once per quarter with no limit on the amount.",
        ("prepayment", "foreclosure", "home loan", "early repayment")),
    Doc("P1-old", "Home loan prepayment and foreclosure", "v1.4", "2024-01-01", "superseded",
        "Floating-rate home loans: a charge of 1% of the principal prepaid applies. Part prepayment is allowed once "
        "per year.", ("prepayment", "foreclosure", "home loan")),
    Doc("P2", "Personal loan terms and fees", "v3.0", "2026-07-01", "current",
        "Personal loans range from 12 to 60 months. The processing fee is 1.5% of the sanctioned amount plus "
        "applicable taxes. Applicants must be 21 or older with net monthly income of at least 25,000 rupees. "
        "There is no charge for prepaying a personal loan after 12 instalments.",
        ("personal loan", "processing fee", "eligibility", "tenure", "age", "income")),
    Doc("P3", "Credit card charges", "v1.8", "2026-05-15", "current",
        "The annual fee is 500 rupees, waived when yearly spends reach 120,000 rupees. A late payment fee of 500 "
        "rupees applies if the minimum due is missed. Interest is 3.4% per month on unpaid balances. Cash withdrawal "
        "attracts a fee of 2.5% of the amount, with a minimum of 300 rupees.",
        ("credit card", "annual fee", "late payment", "interest", "cash withdrawal", "minimum due")),
    Doc("P4", "Savings account charges", "v2.4", "2026-02-01", "current",
        "The minimum average monthly balance is 5,000 rupees. If it is not maintained, a charge of 150 rupees per "
        "month applies. Debit card issuance is free. Cheque book issuance is free for the first 25 leaves each year.",
        ("savings account", "minimum balance", "debit card", "cheque book")),
    Doc("P5", "How loan decisions are made", "v1.2", "2026-09-01", "current",
        "Loan decisions consider the debt-to-income ratio, credit card utilisation, length of credit history, recent "
        "credit applications and repayment record. Religion, gender, caste, marital status and PIN code are never "
        "used. Every declined applicant is given the principal reasons and may request a human review.",
        ("loan decision", "credit assessment", "explainability", "human review", "fairness")),
    Doc("P6", "Complaints and escalation", "v2.0", "2026-03-01", "current",
        "You can complain at any branch, in the app or on the website. We acknowledge within 2 working days and aim "
        "to resolve within 30 days. If you are not satisfied, you can escalate to the RBI Integrated Ombudsman.",
        ("complaint", "grievance", "ombudsman", "escalation")),
    Doc("P7", "Lost or stolen card", "v1.5", "2026-06-01", "current",
        "Block a lost or stolen card at once in the app or on the 24 hour helpline. Report unauthorised transactions "
        "within 3 working days to keep your liability at zero. A replacement card is issued within 7 working days.",
        ("lost card", "stolen card", "fraud", "unauthorised transaction", "replacement card")),
    Doc("P8", "Fixed deposits", "v2.2", "2026-08-01", "current",
        "Fixed deposits start at 10,000 rupees with tenures from 7 days to 10 years. Withdrawing early lowers the "
        "interest rate by 1% for the period the money stayed in. Senior citizens receive an additional 0.5%.",
        ("fixed deposit", "premature withdrawal", "deposit interest", "senior citizen")),
    Doc("P9", "Loan against property", "v1.1", "2026-10-01", "current",
        "Loans against property are available from 10 lakh to 5 crore rupees for tenures up to 15 years. The maximum "
        "loan to value is 60% of the assessed market value. Processing fee is 1% of the sanctioned amount.",
        ("loan against property", "loan to value", "secured loan")),
    Doc("P10", "Festive offer on personal loans", "v1.0", "2025-10-01", "superseded",
        "Processing fee waived on personal loans sanctioned between 1 October 2025 and 30 November 2025.",
        ("personal loan", "festive offer", "processing fee")),
]

CURRENT = [d for d in DOCS if d.status == "current"]
BY_ID = {d.id: d for d in DOCS}


# ---------------------------------------------------------------- the live corpus: built-in plus uploaded

def _uploaded(db):
    from sqlalchemy import select
    from ..models import PolicyChunk, PolicyDocument
    live = db.scalars(select(PolicyDocument).where(PolicyDocument.status == "live")).all()
    chunks = {}
    if live:
        for c in db.scalars(select(PolicyChunk).where(PolicyChunk.document_id.in_([d.id for d in live]))
                            .order_by(PolicyChunk.document_id, PolicyChunk.seq)).all():
            chunks.setdefault(c.document_id, []).append(c)
    return live, chunks


def chunk_id(code: str, page: int, seq: int) -> str:
    return f"{code} p{page}.{seq}"


def live_docs(db=None) -> list[Doc]:
    """What the assistant may answer from right now: the built-in sample policies, minus any that an uploaded
    policy has replaced, plus every passage of every published upload."""
    if db is None:
        return list(CURRENT)
    live, chunks = _uploaded(db)
    replaced = {d.supersedes for d in live if d.supersedes} | {d.code for d in live}
    out = [d for d in CURRENT if d.id not in replaced]
    for d in live:
        for c in chunks.get(d.id, []):
            out.append(Doc(chunk_id(d.code, c.page, c.seq), d.title, d.version, d.effective, "current", c.text,
                           (d.title,)))
    return out


def lookup(db, doc_id: str) -> Doc | None:
    for d in live_docs(db):
        if d.id == doc_id:
            return d
    return BY_ID.get(doc_id)


def corpus_version(db=None) -> str:
    """Changes whenever the set of answerable documents changes, and is logged with every answer, so any
    answer can be traced to the exact corpus it came from (kit LOG-01)."""
    import hashlib
    if db is None:
        return CORPUS_VERSION
    live, _ = _uploaded(db)
    if not live:
        return CORPUS_VERSION
    key = ",".join(f"{d.id}:{d.code}:{d.version}" for d in sorted(live, key=lambda x: x.id))
    return f"{CORPUS_VERSION}+{hashlib.sha256(key.encode()).hexdigest()[:8]}"
