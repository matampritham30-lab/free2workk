from datetime import datetime, timedelta, timezone

from conftest import login, booking_payload
from extensions import db
from models import Booking, EmailOTP, Review


def test_home_and_services(client):
    assert client.get("/").status_code == 200
    r = client.get("/api/services").get_json()
    assert len(r["services"]) == 8
    assert all(s["rating"] is None for s in r["services"])      # no invented rating
    assert any(rv.get("sample") for s in r["services"] for rv in s["reviews"])


def test_security_headers(client):
    h = client.get("/").headers
    assert "default-src 'self'" in h["Content-Security-Policy"] and h["X-Frame-Options"] == "DENY"


def test_otp_flow_and_resend_cooldown(client, sent):
    r = login(client, sent)
    assert r.get_json()["ok"] and client.get("/api/me").get_json()["customer"]["email"] == "asha@example.com"
    # cooldown: second request right away is refused
    client.post("/api/auth/logout")
    client.post("/api/auth/guest/send-otp", json={"name": "Asha", "phone": "9876543210", "email": "b@example.com"})
    again = client.post("/api/auth/guest/send-otp", json={"name": "Asha", "phone": "9876543210", "email": "b@example.com"})
    assert again.status_code == 429


def test_otp_wrong_code_attempt_limit_and_no_reuse(client, sent, app):
    client.post("/api/auth/guest/send-otp", json={"name": "Asha", "phone": "9876543210", "email": "c@example.com"})
    for _ in range(5):
        assert client.post("/api/auth/guest/verify-otp", json={"email": "c@example.com", "otp": "000000"}).status_code == 400
    code = sent[-1].split("code is ")[1][:6]
    r = client.post("/api/auth/guest/verify-otp", json={"email": "c@example.com", "otp": code})
    assert r.status_code == 429                                   # locked after 5 attempts


def test_otp_expiry(client, sent, app):
    client.post("/api/auth/guest/send-otp", json={"name": "Asha", "phone": "9876543210", "email": "d@example.com"})
    with app.app_context():
        rec = EmailOTP.query.first(); rec.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1); db.session.commit()
    code = sent[-1].split("code is ")[1][:6]
    assert client.post("/api/auth/guest/verify-otp", json={"email": "d@example.com", "otp": code}).status_code == 410


def test_phone_validation(client, sent):
    r = client.post("/api/auth/guest/send-otp", json={"name": "Asha", "phone": "12345", "email": "e@example.com"})
    assert r.status_code == 400


def test_booking_requires_login(client):
    assert client.post("/api/bookings", json=booking_payload()).status_code == 401


def test_booking_rules(client, sent):
    login(client, sent)
    ok = client.post("/api/bookings", json=booking_payload())
    assert ok.status_code == 201 and ok.get_json()["booking"]["status"] == "Pending"
    assert client.post("/api/bookings", json=booking_payload()).status_code == 400            # duplicate slot
    assert client.post("/api/bookings", json=booking_payload(locality="Mumbai")).status_code == 400
    assert client.post("/api/bookings", json=booking_payload(pincode="56")).status_code == 400
    soon = datetime.now() + timedelta(hours=1)
    assert client.post("/api/bookings", json=booking_payload(date=soon.strftime("%Y-%m-%d"), time=soon.strftime("%H:%M"))).status_code == 400
    far = datetime.now() + timedelta(days=90)
    assert client.post("/api/bookings", json=booking_payload(date=far.strftime("%Y-%m-%d"))).status_code == 400
    assert client.post("/api/bookings", json=booking_payload(service_id=999)).status_code == 400


def test_cancel_reschedule_and_ownership(client, app, sent):
    login(client, sent)
    b = client.post("/api/bookings", json=booking_payload()).get_json()["booking"]
    d, _ = booking_payload()["date"], None
    new_date = (datetime.strptime(d, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    r = client.post(f"/api/bookings/{b['id']}/reschedule", json={"date": new_date, "time": "13:00"})
    assert r.status_code == 200 and r.get_json()["booking"]["time"].startswith("01:00")
    # another customer cannot touch it
    other = app.test_client(); login(other, sent, "other@example.com")
    assert other.post(f"/api/bookings/{b['id']}/cancel").status_code == 404
    assert client.post(f"/api/bookings/{b['id']}/cancel").status_code == 200
    assert client.post(f"/api/bookings/{b['id']}/cancel").status_code == 400                 # already cancelled


def test_review_only_for_completed_and_once(client, app, sent):
    login(client, sent)
    b = client.post("/api/bookings", json=booking_payload()).get_json()["booking"]
    review = {"booking_id": b["id"], "rating": 5, "quality": 5, "professionalism": 4, "comment": "Very tidy work, thanks."}
    assert client.post("/api/reviews", json=review).status_code == 400                       # still Pending
    with app.app_context():
        db.session.get(Booking, b["id"]).status = "Completed"; db.session.commit()
    assert client.post("/api/reviews", json=review).status_code == 201
    assert client.post("/api/reviews", json=review).status_code == 400                       # one per booking
    svc = [s for s in client.get("/api/services").get_json()["services"] if s["id"] == 1][0]
    assert svc["rating"] == 5.0 and svc["review_count"] == 1


def test_addresses_and_notifications(client, sent):
    login(client, sent)
    a = {"label": "Home", "address": "12 MG Road, near park", "locality": "HSR Layout", "pincode": "560102"}
    assert client.post("/api/addresses", json=a).status_code == 201
    dash = client.get("/api/dashboard").get_json()
    assert len(dash["addresses"]) == 1
    assert client.delete(f"/api/addresses/{dash['addresses'][0]['id']}").status_code == 200
    client.post("/api/bookings", json=booking_payload())
    assert client.post("/api/notifications/read-all").status_code == 200
    assert all(n["read"] for n in client.get("/api/dashboard").get_json()["notifications"])


def test_cli_status_flow(app, client, sent):
    login(client, sent)
    ref = client.post("/api/bookings", json=booking_payload()).get_json()["booking"]["confirmation"]
    runner = app.test_cli_runner()
    assert "Confirmed" in runner.invoke(args=["booking-status", ref, "Confirmed", "--arrival", "2-3 PM"]).output
    bad = runner.invoke(args=["booking-status", ref, "Pending"])
    assert bad.exit_code != 0
    assert runner.invoke(args=["booking-status", ref, "Completed"]).exit_code == 0


def test_api_errors_are_json(client):
    r = client.get("/api/nope")
    assert r.status_code == 404 and r.get_json()["ok"] is False
