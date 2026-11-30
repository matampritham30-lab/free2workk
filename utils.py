"""Small shared helpers: validation, e-mail, OTP hashing, auth decorator, JSON shapes."""
import hashlib
import hmac
import os
import re
import smtplib
import ssl
from datetime import datetime, timedelta, date, time
from email.message import EmailMessage
from functools import wraps
from zoneinfo import ZoneInfo

from email_validator import validate_email, EmailNotValidError
from flask import current_app, jsonify, session

import config as cfg
from extensions import db
from models import Customer, Notification, utcnow

TZ = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def json_error(message, status=400, **extra):
    return jsonify({"ok": False, "message": message, **extra}), status


def current_customer():
    cid = session.get("customer_id")
    return db.session.get(Customer, cid) if cid else None


def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not current_customer():
            return json_error("Please verify your email or sign in before continuing.", 401)
        return fn(*a, **kw)
    return wrapper


def notify(customer_id, title, message, booking_id=None, kind="booking"):
    db.session.add(Notification(customer_id=customer_id, title=title[:150], message=message[:500],
                                booking_id=booking_id, kind=kind))


def valid_email(raw):
    try:
        return validate_email((raw or "").strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        return None


def valid_phone(raw):
    """Indian mobile number: returns 10 digits or None. Accepts +91 / 91 / 0 prefixes."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if re.fullmatch(r"[6-9]\d{9}", digits) else None


def clean_text(value, max_len):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", (value or "")).strip()[:max_len]


def mail_configured():
    return all(os.getenv(k) for k in ("MAIL_SERVER", "MAIL_USERNAME", "MAIL_PASSWORD"))


def send_email(to, subject, body):
    host = (os.getenv("MAIL_SERVER") or "").strip()
    user = (os.getenv("MAIL_USERNAME") or "").strip()
    # Google shows app passwords as "abcd efgh ijkl mnop"; the real value has no spaces.
    password = (os.getenv("MAIL_PASSWORD") or "").replace(" ", "").strip()
    sender = (os.getenv("MAIL_DEFAULT_SENDER") or user).strip()
    if not all([host, user, password, sender]):
        raise RuntimeError("Email delivery is not configured. Add SMTP settings to .env before requesting an OTP.")
    port = int(os.getenv("MAIL_PORT", "587").strip() or 587)
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, sender, to
    msg.set_content(body)
    ctx = ssl.create_default_context()
    if port == 465:  # implicit SSL
        smtp = smtplib.SMTP_SSL(host, port, timeout=20, context=ctx)
    else:            # STARTTLS (587)
        smtp = smtplib.SMTP(host, port, timeout=20)
    with smtp:
        smtp.ehlo()
        if port != 465:
            smtp.starttls(context=ctx)
            smtp.ehlo()
        smtp.login(user, password)
        smtp.send_message(msg)


def otp_digest(email, code):
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, f"{email}:{code}".encode(), hashlib.sha256).hexdigest()


def parse_slot(date_str, time_str):
    """Validate a requested slot against the business rules.

    Returns (naive_utc_datetime, None) or (None, error_message).
    """
    try:
        local = datetime.fromisoformat(f"{date_str}T{time_str}").replace(tzinfo=TZ)
    except (TypeError, ValueError):
        return None, "Choose a valid booking date and time."
    now = datetime.now(TZ)
    if local < now + timedelta(hours=cfg.MIN_NOTICE_HOURS):
        return None, f"Bookings must be made at least {cfg.MIN_NOTICE_HOURS} hours before the requested service time."
    if local > now + timedelta(days=cfg.MAX_ADVANCE_DAYS):
        return None, f"Bookings can be requested up to {cfg.MAX_ADVANCE_DAYS} days ahead."
    if not (cfg.SERVICE_OPEN_HOUR <= local.hour < cfg.SERVICE_CLOSE_HOUR):
        return None, f"Service hours are {cfg.SERVICE_OPEN_HOUR}:00 AM to {cfg.SERVICE_CLOSE_HOUR - 12}:00 PM."
    return local.astimezone(UTC).replace(tzinfo=None), None


def to_local(dt):
    return dt.replace(tzinfo=UTC).astimezone(TZ)


def booking_json(b):
    local = to_local(b.booking_at)
    return {
        "id": b.id, "confirmation": b.confirmation, "service": b.service.name, "service_id": b.service_id,
        "icon": b.service.icon, "date": local.strftime("%d %b %Y"), "date_iso": local.strftime("%Y-%m-%d"),
        "time": local.strftime("%I:%M %p"), "time_iso": local.strftime("%H:%M"),
        "address": b.address_line, "locality": b.locality, "pincode": b.pincode, "status": b.status,
        "estimated_arrival": b.estimated_arrival, "problem": b.problem, "instructions": b.instructions or "",
        "reviewed": bool(b.review),
        "timeline": [{"status": e.status, "note": e.note,
                      "at": to_local(e.created_at).strftime("%d %b, %I:%M %p")} for e in b.events],
    }
