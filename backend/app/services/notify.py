"""Email alerts to staff when a customer needs a person: a complaint, a flagged answer, a call-back request,
or a request for a human review of a decision.

Delivery never blocks or breaks the customer's request. Emails are sent in the background after the complaint is
saved, and a failed send is recorded in the audit trail instead of being shown to the customer, whose complaint
is safe either way.

With SMTP_HOST blank, emails are written to backend/outbox/ as .eml files (open them in any mail program). That is
the development setting: everything works, nothing leaves the machine. With BREVO_API_KEY set, mail goes through
Brevo's HTTPS API instead of SMTP, for hosts that block SMTP ports (Render's free tier does).
"""
from __future__ import annotations

import logging
import smtplib
import socket
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

from ..config import settings

log = logging.getLogger("clearbank.notify")
OUTBOX = Path(__file__).resolve().parent.parent.parent / "outbox"

LABEL = {"complaint": "New complaint", "wrong_answer": "Answer flagged as wrong",
         "callback": "Call-back requested", "review_request": "Human review requested"}


def recipients() -> list[str]:
    return [e.strip() for e in settings.alert_emails.split(",") if e.strip()]


def kinds() -> set[str]:
    return {k.strip() for k in settings.notify_on.split(",") if k.strip()}


def _transport() -> str:
    if settings.brevo_api_key:
        return "api"
    if settings.smtp_host:
        return "smtp"
    return "outbox" if settings.email_outbox else "off"


def mode() -> str:
    if not recipients():
        return "off"
    return _transport()


def status() -> dict:
    """Safe to show an admin: never includes the password."""
    return {"mode": mode(), "recipients": recipients(), "notify_on": sorted(kinds()),
            "smtp_host": "Brevo HTTPS API" if settings.brevo_api_key else (settings.smtp_host or None),
            "smtp_port": 443 if settings.brevo_api_key else (settings.smtp_port if settings.smtp_host else None),
            "sender": sender() if recipients() else None,
            "password_set": bool(settings.brevo_api_key or settings.smtp_password), "password_hint": password_hint()}


def sender() -> str:
    return settings.smtp_from or settings.smtp_username or "clearbank@localhost"


def one_line(text: str, limit: int = 150) -> str:
    """Collapse whitespace so customer text can never add a line to an email header. A subject such as
    'Refund\\r\\nBcc: someone@example.com' would otherwise smuggle in a recipient."""
    return " ".join(str(text).split())[:limit]


def build(subject: str, body: str, to: list[str] | None = None) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = one_line(subject, 200)
    msg["From"] = sender()
    msg["To"] = ", ".join(to if to is not None else recipients())
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="clearbank.local")
    msg.set_content(body)
    return msg


def friendly(exc: Exception) -> str:
    """Name the actual failure. Ordering matters: every SMTP error and every SSL error is also an OSError, so the
    specific cases must be checked before the general network one. Getting this wrong once sent a user chasing
    ports when Gmail had actually rejected the login."""
    where = f"{settings.smtp_host}:{settings.smtp_port}"
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return ("The mail server rejected the username or password. For Gmail, SMTP_PASSWORD must be a 16-letter "
                "App Password, not your normal Google password.")
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return ("The mail server hung up during sign-in. This almost always means the password isn’t accepted: for "
                "Gmail, check SMTP_PASSWORD is a 16-letter App Password with no spaces.")
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "The mail server refused the recipient address. Check ALERT_EMAILS."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "The mail server refused the sender. Set SMTP_FROM to the same address as SMTP_USERNAME."
    if isinstance(exc, smtplib.SMTPException):
        return f"The mail server returned an error ({type(exc).__name__})."
    if isinstance(exc, ssl.SSLCertVerificationError):
        return ("The mail server’s certificate couldn’t be verified. Antivirus email scanning or a network proxy may "
                "be intercepting the connection.")
    if isinstance(exc, socket.gaierror):
        return f"Couldn’t find {settings.smtp_host}. Check SMTP_HOST and your internet connection."
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return f"Timed out reaching {where}. The network may block outgoing mail: try SMTP_PORT=465 or another network."
    if isinstance(exc, ConnectionRefusedError):
        return f"{where} refused the connection. Check SMTP_PORT (587 or 465 for Gmail)."
    if isinstance(exc, OSError):
        return f"Network error reaching {where} ({type(exc).__name__})."
    return f"Sending failed ({type(exc).__name__})."


def password_hint() -> str | None:
    """Gmail App Passwords are exactly 16 letters. Anything else is a placeholder, a pasted space, or the normal
    account password, all of which fail at login with an unhelpful hang-up."""
    pw = settings.smtp_password
    if "gmail" not in settings.smtp_host.lower() or not pw:
        return None
    if " " in pw:
        return "SMTP_PASSWORD contains spaces. Paste the App Password without them."
    if len(pw) != 16:
        return f"Gmail App Passwords are 16 letters; SMTP_PASSWORD is {len(pw)}. It may still be a placeholder."
    return None


def customer_mode() -> str:
    """Customer emails don't need ALERT_EMAILS, only a way to send: SMTP, or the outbox folder in development."""
    if not settings.notify_customers:
        return "off"
    return _transport()


def send(subject: str, body: str) -> dict:
    return send_to(recipients(), subject, body, mode())


def send_to(to: list[str], subject: str, body: str, m: str | None = None) -> dict:
    m = m or customer_mode()
    if m == "off" or not to:
        return {"delivered": False, "mode": "off", "error": "No recipients: set ALERT_EMAILS in .env."}
    msg = build(subject, body, to)
    try:
        if m == "outbox":
            OUTBOX.mkdir(exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
            path = OUTBOX / f"{stamp}.eml"
            path.write_bytes(bytes(msg))
            return {"delivered": True, "mode": "outbox", "error": None, "file": path.name}
        if m == "api":
            import httpx
            r = httpx.post("https://api.brevo.com/v3/smtp/email", timeout=20,
                           headers={"api-key": settings.brevo_api_key, "accept": "application/json"},
                           json={"sender": {"name": "Timber", "email": sender()}, "to": [{"email": e} for e in to],
                                 "subject": one_line(subject, 200), "textContent": body})
            if r.status_code >= 400:
                return {"delivered": False, "mode": "api", "detail": f"HTTP {r.status_code}",
                        "error": {401: "Brevo rejected the API key. Check BREVO_API_KEY.",
                                  400: "Brevo refused the message. SMTP_FROM must be a sender verified in Brevo."
                                  }.get(r.status_code, f"Brevo answered {r.status_code}: {r.text[:120]}")}
            return {"delivered": True, "mode": "api", "error": None}
        ctx = ssl.create_default_context()
        if settings.smtp_port == 465:
            server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=20, context=ctx)
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20)
        with server:
            if settings.smtp_port != 465:
                server.starttls(context=ctx)
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(msg)
        return {"delivered": True, "mode": "smtp", "error": None}
    except Exception as exc:  # a mail problem must never surface as a customer-facing error
        log.warning("Alert email failed: %s", type(exc).__name__)
        return {"delivered": False, "mode": m, "error": friendly(exc), "detail": type(exc).__name__}


def _deliver(kind: str, ref: str, subject: str, body: str) -> None:
    from ..db import SessionLocal
    from . import audit

    result = send(subject, body)
    with SessionLocal() as db:
        audit.record(db, None, "notification_sent" if result["delivered"] else "notification_failed",
                     {"ref": ref, "kind": kind, "mode": result["mode"], "error": result["error"]})


def grievance_alert(grievance_id: int) -> None:
    """Background task: runs after the complaint is saved and the customer already has their reference."""
    from ..db import SessionLocal
    from ..models import Grievance, User

    with SessionLocal() as db:
        g = db.get(Grievance, grievance_id)
        if not g or g.kind not in kinds() or mode() == "off":
            return
        u = db.get(User, g.user_id)
        subject = f"[Timber] {LABEL[g.kind]} {g.ref}: {g.subject}"
        lines = [
            f"{LABEL[g.kind]}.",
            "",
            f"Reference:  {g.ref}",
            f"Customer:   {u.full_name} <{u.email}>" if u else "Customer:   unknown",
            f"Received:   {g.created_at:%d %b %Y, %H:%M} UTC",
            f"Subject:    {one_line(g.subject)}",
        ]
        if g.chat_log_id:
            lines.append(f"About:      assistant answer #{g.chat_log_id}")
        lines += ["", g.description.strip() or "(No further details given.)", "",
                  f"Open it in the admin console: {settings.frontend_url}/admin",
                  "", "Reply within 2 working days to meet the acknowledgement promise in policy P6."]
        ref, kind = g.ref, g.kind
    _deliver(kind, ref, subject, "\n".join(lines))


def review_alert(application_id: int) -> None:
    from ..db import SessionLocal
    from ..models import Application, User

    if "review_request" not in kinds() or mode() == "off":
        return
    with SessionLocal() as db:
        a = db.get(Application, application_id)
        if not a:
            return
        u = db.get(User, a.user_id)
        subject = f"[Timber] {LABEL['review_request']}: application #{a.id}"
        body = "\n".join([
            "A customer has asked for a person to review their declined loan application.", "",
            f"Application: #{a.id}, {a.loan_amount:,.0f} rupees over {a.tenure_months} months",
            f"Customer:    {u.full_name} <{u.email}>" if u else "Customer:    unknown",
            "", f"Open the review queue: {settings.frontend_url}/reviews"])
    _deliver("review_request", f"application #{application_id}", subject, body)


# ---------------------------------------------------------------- emails to customers

OPTIONAL = {"complaint_received", "request_closed", "review_decided"}  # updates a customer can switch off (DPDP s7(a))


def _to_customer(user_id: int, event: str, ref: str, subject: str, body: str, even_if_closed: bool = False) -> None:
    from ..db import SessionLocal
    from ..models import User
    from ..privacy.service import allowed, contact_email
    from . import audit

    if customer_mode() == "off":
        return
    with SessionLocal() as db:
        u = db.get(User, user_id)
        if not u or not (u.is_active or even_if_closed):
            return
        if event in OPTIONAL and not allowed(db, user_id, "email_updates"):
            audit.record(db, user_id, "customer_email_skipped", {"about": event, "ref": ref,
                                                                 "reason": "customer switched off email updates"})
            return
        email, name = contact_email(u), u.full_name.split()[0]
    result = send_to([email], subject, f"Dear {name},\n\n{body}\n\nTimber\n\nThis is a prototype with sample "
                                       "data, not a real bank.")
    with SessionLocal() as db:
        audit.record(db, user_id, "customer_email_sent" if result["delivered"] else "customer_email_failed",
                     {"about": event, "ref": ref, "mode": result["mode"], "error": result["error"]})


def complaint_received(grievance_id: int) -> None:
    from ..db import SessionLocal
    from ..models import Grievance

    with SessionLocal() as db:
        g = db.get(Grievance, grievance_id)
        if not g or g.kind != "complaint":
            return
        uid, ref, subj = g.user_id, g.ref, one_line(g.subject)
    _to_customer(uid, "complaint_received", ref, f"We’ve received your complaint {ref}",
                 f"Thank you for telling us about this: “{subj}”.\n\nYour reference is {ref}. A member of our "
                 "team will look at it and reply within 30 days. If you’re not satisfied with our answer, you "
                 "can escalate to the RBI Integrated Ombudsman.")


def request_closed(grievance_id: int) -> None:
    from ..db import SessionLocal
    from ..models import Grievance

    with SessionLocal() as db:
        g = db.get(Grievance, grievance_id)
        if not g or g.status not in ("resolved", "closed"):
            return
        uid, ref, subj, note, status = g.user_id, g.ref, one_line(g.subject), g.resolution or "", g.status
    _to_customer(uid, "request_closed", ref, f"Update on {ref}: {status}",
                 f"Your request “{subj}” ({ref}) has been {status}.\n\nWhat we did:\n{note}\n\nIf you’re not "
                 "satisfied with this, reply to us or escalate to the RBI Integrated Ombudsman.")


def review_decided(application_id: int) -> None:
    from ..db import SessionLocal
    from ..models import Application
    from .oversight import latest_review

    with SessionLocal() as db:
        a = db.get(Application, application_id)
        r = latest_review(db, application_id) if a else None
        if not a or not r:
            return
        uid, outcome, note = a.user_id, r.outcome_after, r.note
    verdict = "approved" if outcome == "approved" else "not approved"
    _to_customer(uid, "review_decided", f"application #{application_id}",
                 f"Your loan application #{application_id} has been reviewed",
                 f"A member of our team has reviewed your application #{application_id}. It has been {verdict}."
                 f"\n\nTheir reasons:\n{note}\n\nYou can see the details at {settings.frontend_url}/applications/"
                 f"{application_id}.")


def password_reset_link(user_id: int, token: str) -> None:
    _to_customer(user_id, "password_reset", "password reset", "Reset your Timber password",
                 f"Someone asked to reset the password for your Timber account. If it was you, open this link "
                 f"within 30 minutes:\n\n{settings.frontend_url}/reset#token={token}\n\nIf it wasn’t you, ignore "
                 "this email. Your password won’t change.")


def google_account_reminder(user_id: int) -> None:
    _to_customer(user_id, "password_reset", "google account", "About your Timber sign-in",
                 "Someone asked to reset the password for your Timber account. Your account signs in with "
                 "Google and has no Timber password, so there’s nothing to reset: use “Continue with Google” "
                 "on the sign-in page.")


def password_changed(user_id: int) -> None:
    _to_customer(user_id, "password_changed", "password", "Your Timber password was changed",
                 "Your Timber password has just been changed, and you’ve been signed out everywhere else. If "
                 "you didn’t do this, contact us straight away.")


def data_request_received(request_id: int) -> None:
    from ..db import SessionLocal
    from ..models import DataRequest
    with SessionLocal() as db:
        r = db.get(DataRequest, request_id)
        uid, ref, kind, due = r.user_id, r.ref, r.kind, r.due_at
    what = "erase your account" if kind == "erasure" else "correct your information"
    _to_customer(uid, "data_request_received", ref, f"We’ve received your request {ref}",
                 f"We’ve received your request to {what} (reference {ref}). We’ll reply by {due:%d %B %Y} at the "
                 "latest. You can follow it on the My data page.")


def data_request_closed(request_id: int) -> None:
    from ..db import SessionLocal
    from ..models import DataRequest
    with SessionLocal() as db:
        r = db.get(DataRequest, request_id)
        uid, ref, kind, status, note = r.user_id, r.ref, r.kind, r.status, r.resolution
        kept = [x for x in (r.outcome or {}).get("rows", []) if x["action"] == "keep"]
    lines = [f"Your request {ref} is {'done' if status == 'completed' else 'declined'}.", "", note or ""]
    if kind == "erasure" and status == "completed":
        lines += ["", "Erased now: your sign-in, your questions to the assistant and your nominee.",
                  "The law makes us keep these for a while longer, locked away, and we erase them on these dates:"]
        from datetime import datetime
        lines += [f"- {x['what']}: until {datetime.fromisoformat(x['until']):%d %B %Y}" for x in kept if x["until"]]
    _to_customer(uid, "data_request_closed", ref, f"Your request {ref}", "\n".join(lines), even_if_closed=True)
