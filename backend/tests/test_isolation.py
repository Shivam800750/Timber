"""The suite must behave the same on every machine, whatever is in that machine's .env."""
from app.config import settings
from app.services import llm, notify


def test_suite_ignores_the_developers_env_file():
    assert settings.google_client_id == "" and settings.google_client_secret == ""
    assert settings.anthropic_key == "" and llm.get_provider() is None


def test_suite_can_never_send_real_email():
    assert settings.smtp_host == "" and settings.smtp_password == ""
    assert notify.mode() == "off"
