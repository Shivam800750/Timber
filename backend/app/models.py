from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, UTCDateTime


def now():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(100))
    # Null for accounts that only sign in with Google.
    password_hash: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Google's stable user id ("sub"). Matched on before email, because an email can change hands.
    google_sub: Mapped[str | None] = mapped_column(String(64), unique=True, index=True, nullable=True)
    role: Mapped[str] = mapped_column(String(20), default="customer")  # customer | reviewer | auditor | admin
    # Suspended accounts keep their history but cannot sign in. Deleting a user would orphan decisions
    # and chat logs that the audit trail has to keep (kit LOG-02).
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Bumped on password reset. Every session cookie carries the epoch it was issued in, so bumping it signs the
    # account out everywhere at once.
    session_epoch: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    # DPDP s14: someone who may exercise this customer's rights on death or incapacity. {name, relationship, email}
    nominee: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # When the account was closed on an erasure request. The record is then restricted: sign-in is gone, and what
    # the law makes the bank keep waits here until its retention period ends (see app/privacy).
    erased_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class Application(Base):
    __tablename__ = "applications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    loan_amount: Mapped[float] = mapped_column(Float)
    tenure_months: Mapped[int] = mapped_column(Integer)
    monthly_income: Mapped[float] = mapped_column(Float)
    existing_emi: Mapped[float] = mapped_column(Float)
    card_limit: Mapped[float] = mapped_column(Float)
    card_balance: Mapped[float] = mapped_column(Float)
    credit_history_months: Mapped[int] = mapped_column(Integer)
    num_late_payments_24m: Mapped[int] = mapped_column(Integer, default=0)
    num_enquiries_6m: Mapped[int] = mapped_column(Integer, default=0)
    # What the model decided. Never changed afterwards: the audit trail needs the original decision.
    outcome: Mapped[str] = mapped_column(String(20))
    decision: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)

    # Human oversight (kit domain 7). final_outcome is what the customer actually gets; it differs from outcome
    # only when a reviewer overturns the model.
    final_outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)
    review_status: Mapped[str] = mapped_column(String(20), default="none", server_default="none")
    # none | pending | upheld | overturned
    review_reason: Mapped[str | None] = mapped_column(String(30), nullable=True)  # customer_request | borderline
    review_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    review_claimed_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    review_claimed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # What the attached documents showed, compared with what the applicant declared. See services/documents.py.
    evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Document(Base):
    """A payslip or bank statement a customer uploaded. The file itself is stored on disk under a random name;
    the customer's own filename is kept only for display."""
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id"), index=True, nullable=True)
    kind: Mapped[str] = mapped_column(String(20))  # payslip | bank_statement
    filename: Mapped[str] = mapped_column(String(120))
    stored_name: Mapped[str] = mapped_column(String(64), unique=True)
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    pages: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20))  # verified | incomplete | flagged | unreadable
    extracted: Mapped[dict] = mapped_column(JSON, default=dict)
    findings: Mapped[list] = mapped_column(JSON, default=list)
    checks: Mapped[list] = mapped_column(JSON, default=list)
    method: Mapped[str] = mapped_column(String(20), default="rules")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class PolicyDocument(Base):
    """An approved policy or regulator circular the assistant may answer from. Drafts are invisible to customers
    until an admin publishes them; a published document is never edited, only superseded or retired."""
    __tablename__ = "policy_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), index=True)        # e.g. RBI/2025-26/45 or P2
    title: Mapped[str] = mapped_column(String(200))
    version: Mapped[str] = mapped_column(String(20))
    effective: Mapped[str] = mapped_column(String(10))               # YYYY-MM-DD
    category: Mapped[str] = mapped_column(String(20))                # policy | circular
    supersedes: Mapped[str | None] = mapped_column(String(40), nullable=True)  # code it replaces
    status: Mapped[str] = mapped_column(String(20))                  # draft | quarantined | live | superseded | retired
    filename: Mapped[str] = mapped_column(String(120))
    stored_name: Mapped[str] = mapped_column(String(64), unique=True)
    sha256: Mapped[str] = mapped_column(String(64))
    pages: Mapped[int] = mapped_column(Integer)
    findings: Mapped[list] = mapped_column(JSON, default=list)
    uploaded_by: Mapped[int] = mapped_column(Integer)
    published_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class PolicyChunk(Base):
    """One passage of a policy document: the unit the assistant retrieves and cites, with its page number."""
    __tablename__ = "policy_chunks"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("policy_documents.id"), index=True)
    page: Mapped[int] = mapped_column(Integer)
    seq: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)


class PasswordReset(Base):
    """A one-time reset link. Only a hash of the token is stored, so a copy of the database can't be used to
    reset anyone's password."""
    __tablename__ = "password_resets"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class DecisionReview(Base):
    """One human review of one decision. Append-only: a review is never edited, so the record of who
    overruled the model, when, and why stays intact (kit HUM-01, HUM-03, LOG-01)."""
    __tablename__ = "decision_reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), index=True)
    reviewer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(20))  # uphold | overturn
    outcome_before: Mapped[str] = mapped_column(String(20))
    outcome_after: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(Text)  # shown to the customer
    model_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Time from claiming the case to deciding it. Very short reviews are how rubber-stamping shows up.
    seconds_spent: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now, index=True)


class ChatLog(Base):
    __tablename__ = "chat_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    question: Mapped[str] = mapped_column(Text)  # PII-redacted
    route: Mapped[str] = mapped_column(String(30))
    answer: Mapped[str] = mapped_column(Text)
    sources: Mapped[list] = mapped_column(JSON)
    checks: Mapped[list] = mapped_column(JSON)
    withheld: Mapped[bool] = mapped_column(Boolean, default=False)
    model_version: Mapped[str] = mapped_column(String(60))
    prompt_version: Mapped[str] = mapped_column(String(20))
    corpus_version: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class Grievance(Base):
    __tablename__ = "grievances"
    id: Mapped[int] = mapped_column(primary_key=True)
    ref: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # complaint | wrong_answer | callback
    subject: Mapped[str] = mapped_column(String(150))
    description: Mapped[str] = mapped_column(Text)
    chat_log_id: Mapped[int | None] = mapped_column(ForeignKey("chat_logs.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | in_progress | resolved | closed
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class Transaction(Base):
    """One movement of money on a customer's account. The memo is free text written by whoever sent the payment,
    so it is treated as untrusted data everywhere it appears."""
    __tablename__ = "transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    ref: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    amount: Mapped[float] = mapped_column(Float)
    direction: Mapped[str] = mapped_column(String(6))     # credit | debit
    channel: Mapped[str] = mapped_column(String(10))      # UPI | NEFT | IMPS | CASH | ATM | CARD
    counterparty: Mapped[str] = mapped_column(String(80))
    memo: Mapped[str] = mapped_column(String(140), default="")
    device_new: Mapped[bool] = mapped_column(Boolean, default=False)


class FraudAlert(Base):
    """A rule fired on a customer's transactions. The rule, the figures it fired on and the transactions behind them
    are stored with the alert and never recomputed, so an investigator sees exactly what triggered it."""
    __tablename__ = "fraud_alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True)  # rule + transactions, so a rescan never duplicates
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    rule: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(120))
    facts: Mapped[dict] = mapped_column(JSON)
    transaction_refs: Mapped[list] = mapped_column(JSON)
    score: Mapped[int] = mapped_column(Integer)
    severity: Mapped[str] = mapped_column(String(10))       # high | medium | low
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | escalated | str_drafted | str_approved | closed
    narrative: Mapped[str] = mapped_column(Text)
    narrative_source: Mapped[str] = mapped_column(String(20))  # template | ai_verified
    findings: Mapped[list] = mapped_column(JSON, default=list)  # instruction-like text found in memos
    assigned_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    str_draft: Mapped[str | None] = mapped_column(Text, nullable=True)
    str_drafted_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    str_approved_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now, index=True)


class AlertAction(Base):
    """Append-only record of what each investigator did with an alert, and why."""
    __tablename__ = "alert_actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("fraud_alerts.id"), index=True)
    user_id: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime(), default=now, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    event: Mapped[str] = mapped_column(String(40), index=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class Consent(Base):
    """An append-only ledger: every grant and every withdrawal is a new row, so the bank can show what the customer
    agreed to and when (DPDP s6(10) puts that burden on the bank). The latest row per purpose is the current state."""
    __tablename__ = "consents"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(40))
    granted: Mapped[bool] = mapped_column(Boolean)
    notice_version: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)


class DataRequest(Base):
    """A customer's correction or erasure request under the DPDP Act (s12), with its deadline and outcome."""
    __tablename__ = "data_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    ref: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # correction | erasure
    detail: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="received")  # received | completed | declined
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # for an erasure: what was erased, what is kept
    handled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    due_at: Mapped[datetime] = mapped_column(UTCDateTime())
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class EvidencePack(Base):
    """A generated audit evidence pack. The PDF is kept byte for byte with its SHA-256, so a copy handed to an
    examiner can be checked against what the system produced."""
    __tablename__ = "evidence_packs"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    summary: Mapped[dict] = mapped_column(JSON)
    pdf: Mapped[bytes] = mapped_column(LargeBinary)


class StoredFile(Base):
    """An uploaded PDF kept in the database (FILE_STORAGE=db), for hosts whose disk doesn't survive a restart."""
    __tablename__ = "stored_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    area: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=now)
