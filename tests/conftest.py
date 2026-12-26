import os

# Must be set before the app is imported so tests never touch your real dev.db.
os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["DEBUG"] = "true"
os.environ["SECRET_KEY"] = "test-secret-key-only-for-tests-0123456789abcdef"

import pytest  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

from app.core.db import engine  # noqa: E402
from app.main import app  # noqa: E402,F401  (imports all models)


@pytest.fixture(autouse=True)
def fresh_db():
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)
    yield


@pytest.fixture
def sms(monkeypatch):
    """Captures the last SMS per phone number instead of printing it."""
    sent = {}

    def fake_send_sms(phone, message):
        sent[phone] = message

    monkeypatch.setattr("app.services.otp.send_sms", fake_send_sms)
    return sent
