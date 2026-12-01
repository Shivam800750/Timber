import os
import tempfile

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"
os.environ["SECRET_KEY"] = "test-secret-key-test-secret-key-0123456789"
# Never read the developer's .env, and blank anything that talks to the outside world. Setting these to "" (rather
# than removing them) matters: a removed variable would be filled back in from .env.
os.environ["CLEARBANK_IGNORE_DOTENV"] = "1"
for key in ("ANTHROPIC_API_KEY", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "ALERT_EMAILS", "SMTP_HOST",
            "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM"):
    os.environ[key] = ""
os.environ["DB_BOOTSTRAP"] = "create_all"
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp()
os.environ["NOTIFY_CUSTOMERS"] = "false"  # each test builds a throwaway schema

import pytest
from fastapi.testclient import TestClient

from app.db import Base, SessionLocal, engine
from app.main import app
from app.models import User
from app.security import hash_password
from app.services import ratelimit


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    ratelimit.reset()
    with TestClient(app) as c:
        yield c


def signup(client, email="asha@example.com", pw="Sunshine2026x"):
    return client.post("/api/auth/register", json={"email": email, "full_name": "Asha Verma", "password": pw})


def make_staff(role="auditor", email="aud@example.com", pw="AuditorPass99"):
    with SessionLocal() as db:
        db.add(User(email=email, full_name="Staff", role=role, password_hash=hash_password(pw)))
        db.commit()
    return email, pw


GOOD = {"loan_amount": 300000, "tenure_months": 36, "monthly_income": 250000, "existing_emi": 0,
        "card_limit": 200000, "card_balance": 10000, "credit_history_months": 90,
        "num_late_payments_24m": 0, "num_enquiries_6m": 0}
BAD = {"loan_amount": 300000, "tenure_months": 36, "monthly_income": 60000, "existing_emi": 31000,
       "card_limit": 200000, "card_balance": 156000, "credit_history_months": 14,
       "num_late_payments_24m": 3, "num_enquiries_6m": 2}
