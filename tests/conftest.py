import os
import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import create_app  # noqa: E402
from config import TestingConfig  # noqa: E402
from extensions import db  # noqa: E402
from utils import TZ  # noqa: E402


@pytest.fixture()
def app():
    app = create_app(TestingConfig)
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def sent(monkeypatch):
    """Capture OTP e-mails instead of sending them."""
    box = []
    monkeypatch.setattr("routes.auth.send_email", lambda to, subject, body: box.append(body))
    return box


def future_slot(hours=30):
    """A valid slot (inside service hours) at least `hours` ahead."""
    t = datetime.now(TZ) + timedelta(hours=hours)
    t = t.replace(hour=11, minute=0, second=0, microsecond=0)
    if t < datetime.now(TZ) + timedelta(hours=4):
        t += timedelta(days=1)
    return t.strftime("%Y-%m-%d"), "11:00"


def login(client, sent, email="asha@example.com"):
    client.post("/api/auth/guest/send-otp", json={"name": "Asha Rao", "phone": "9876543210", "email": email})
    code = sent[-1].split("code is ")[1][:6]
    return client.post("/api/auth/guest/verify-otp", json={"email": email, "otp": code})


def booking_payload(service_id=1, **over):
    d, t = future_slot()
    p = {"service_id": service_id, "address": "12 MG Road, near the park", "locality": "Indiranagar",
         "pincode": "560038", "date": d, "time": t, "problem": "Tap is leaking badly"}
    p.update(over)
    return p
