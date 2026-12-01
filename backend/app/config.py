import os
import secrets
from pathlib import Path

# Load backend/.env unless told not to. The test suite sets CLEARBANK_IGNORE_DOTENV=1 so that a developer's real
# Google credentials, mail password and API key can never change test results or send real email from a test.
try:
    if os.getenv("CLEARBANK_IGNORE_DOTENV") == "1":
        raise FileNotFoundError
    for line in (Path(__file__).resolve().parent.parent / ".env").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())
except FileNotFoundError:
    pass


class Settings:
    secret_key: str = os.getenv("SECRET_KEY") or secrets.token_urlsafe(48)  # random per run if unset (dev only)
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./clearbank.db")
    cookie_secure: bool = os.getenv("COOKIE_SECURE", "false").lower() == "true"
    token_minutes: int = int(os.getenv("TOKEN_MINUTES", "480"))
    anthropic_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    chat_model: str = os.getenv("CHAT_MODEL", "claude-sonnet-5-5")
    # migrate (default): apply migrations at startup. create_all: test suite only. off: production, where a
    # release step runs `alembic upgrade head`. See app/bootstrap.py.
    db_bootstrap: str = os.getenv("DB_BOOTSTRAP", "migrate")
    demo_rate: float = float(os.getenv("DEMO_RATE", "12.0"))  # annual % used for the proposed EMI
    google_client_id: str = os.getenv("GOOGLE_CLIENT_ID", "")
    google_client_secret: str = os.getenv("GOOGLE_CLIENT_SECRET", "")
    # Where Google sends the person back. Must match a redirect URI registered in Google Cloud exactly.
    google_redirect_uri: str = os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8000/api/auth/google/callback")
    # Where to land the person after sign-in. In dev the React server is on 5173.
    frontend_url: str = os.getenv("FRONTEND_URL", "http://localhost:5173")

    # Email alerts to staff when a customer needs a person. See app/services/notify.py.
    alert_emails: str = os.getenv("ALERT_EMAILS", "")          # comma-separated recipients
    notify_on: str = os.getenv("NOTIFY_ON", "complaint,wrong_answer,callback,review_request")
    smtp_host: str = os.getenv("SMTP_HOST", "")                # blank = write emails to backend/outbox instead
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_username: str = os.getenv("SMTP_USERNAME", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_from: str = os.getenv("SMTP_FROM", "")
    # Uploaded payslips and statements. Kept outside the code folders and never served directly by path.
    upload_dir: str = os.getenv("UPLOAD_DIR", str(Path(__file__).resolve().parent.parent / "uploads"))
    # disk (default) or db. See app/services/files.py.
    file_storage: str = os.getenv("FILE_STORAGE", "disk").lower()
    # Brevo's HTTPS email API, for hosts that block SMTP ports (Render's free tier). When set, it is used instead of
    # SMTP, and SMTP_FROM must be a sender address verified in Brevo.
    brevo_api_key: str = os.getenv("BREVO_API_KEY", "")
    # With no SMTP or Brevo, emails are written to backend/outbox (development). On a host whose disk is wiped,
    # that folder is useless, so render.yaml switches it off and the site says email isn't available instead.
    email_outbox: bool = os.getenv("EMAIL_OUTBOX", "true").lower() == "true"
    # Emails to customers: complaint acknowledgements, outcomes, review decisions, password resets.
    notify_customers: bool = os.getenv("NOTIFY_CUSTOMERS", "true").lower() == "true"

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)


settings = Settings()
