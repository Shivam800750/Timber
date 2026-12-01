import re
from datetime import datetime
from typing import Literal, Annotated

from email_validator import EmailNotValidError, validate_email
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator


def _email(v: str) -> str:
    """Validate shape and normalise, allowing reserved demo domains such as .test and .local.
    Deliverability is not checked: this runs offline, and a DNS lookup on every login would be a liability."""
    try:
        return validate_email(v, check_deliverability=False, test_environment=True).normalized.lower()
    except EmailNotValidError as e:
        raise ValueError(str(e)) from e


EmailStr = Annotated[str, AfterValidator(_email)]


class RegisterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=10, max_length=72)

    @field_validator("password")
    @classmethod
    def strong(cls, v: str) -> str:
        if not (re.search(r"[A-Za-z]", v) and re.search(r"\d", v)):
            raise ValueError("Use at least one letter and one number")
        return v


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


class ForgotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr


class ResetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=10, max_length=72)

    @field_validator("password")
    @classmethod
    def strong(cls, v: str) -> str:
        if not (re.search(r"[A-Za-z]", v) and re.search(r"\d", v)):
            raise ValueError("Use at least one letter and one number")
        return v


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    full_name: str
    role: str


class ApplicationIn(BaseModel):
    """Only these fields exist. Protected attributes (religion, gender, caste, marital status, PIN code)
    are rejected by extra='forbid', so they can never reach the decision model."""

    model_config = ConfigDict(extra="forbid")
    loan_amount: float = Field(ge=10_000, le=5_000_000)
    tenure_months: int = Field(ge=12, le=60)
    monthly_income: float = Field(gt=0, le=10_000_000)
    existing_emi: float = Field(ge=0, le=10_000_000)
    card_limit: float = Field(ge=0, le=10_000_000)
    card_balance: float = Field(ge=0, le=10_000_000)
    credit_history_months: int = Field(ge=0, le=600)
    num_late_payments_24m: int = Field(default=0, ge=0, le=48)
    num_enquiries_6m: int = Field(default=0, ge=0, le=30)
    # Payslips or statements already uploaded through /api/documents. Never fed to the model: they are compared
    # with what was declared, and a mismatch goes to a person.
    document_ids: list[int] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def balance_within_limit(self):
        if self.card_balance > self.card_limit:
            raise ValueError("Card balance can’t be higher than the card limit")
        return self


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    loan_amount: float
    tenure_months: int
    monthly_income: float
    existing_emi: float
    card_limit: float
    card_balance: float
    credit_history_months: int
    num_late_payments_24m: int
    num_enquiries_6m: int
    outcome: str
    final_outcome: str | None = None
    review_status: str = "none"
    review_reason: str | None = None
    review_requested_at: datetime | None = None
    review: dict | None = None
    evidence: dict | None = None
    documents: list = []
    decision: dict
    created_at: datetime


class ChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=2, max_length=300)
    lang: Literal["en", "hi"] | None = None  # left out: answer in the language the question was asked in


class GrievanceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str = Field(pattern="^(complaint|wrong_answer|callback)$")
    subject: str = Field(min_length=3, max_length=150)
    description: str = Field(default="", max_length=2000)
    chat_log_id: int | None = None


class GrievanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ref: str
    kind: str
    subject: str
    status: str
    created_at: datetime
