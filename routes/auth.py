import secrets
import smtplib
from datetime import timedelta

from flask import Blueprint, current_app, request, jsonify, session, redirect, url_for
import hmac

import config as cfg
from extensions import db, limiter, oauth
from models import Customer, EmailOTP, utcnow
from utils import (json_error, current_customer, login_required, valid_email, valid_phone, clean_text,
                   send_email, otp_digest, mail_configured)

bp = Blueprint("auth", __name__)


def _customer_json(c):
    return {"id": c.id, "name": c.name, "email": c.email, "phone": c.phone, "picture": c.picture}


@bp.get("/api/me")
def me():
    c = current_customer()
    return jsonify({"ok": True, "customer": _customer_json(c) if c else None,
                    "google_enabled": bool(oauth.create_client("google"))})


@bp.post("/api/auth/guest/send-otp")
@limiter.limit("5 per 10 minutes")
def send_otp():
    d = request.get_json(silent=True) or {}
    name = clean_text(d.get("name"), 120)
    phone = valid_phone(d.get("phone"))
    email = valid_email(d.get("email"))
    if not email:
        return json_error("Please enter a valid email address.")
    if len(name) < 2:
        return json_error("Enter your full name.")
    if not phone:
        return json_error("Enter a valid 10-digit Indian mobile number.")

    now = utcnow()
    last = EmailOTP.query.filter_by(email=email, verified=False).order_by(EmailOTP.created_at.desc()).first()
    if last and (now - last.created_at).total_seconds() < cfg.OTP_RESEND_SECONDS:
        wait = cfg.OTP_RESEND_SECONDS - int((now - last.created_at).total_seconds())
        return json_error(f"Please wait {wait}s before requesting another code.", 429, retry_after=wait)

    dev_mode = current_app.config["DEV_PRINT_OTP"] and current_app.debug
    if not dev_mode and not current_app.testing and not mail_configured():
        return json_error("Email delivery is not configured. Add SMTP settings to .env before requesting an OTP.", 503)

    code = f"{secrets.randbelow(1000000):06d}"
    EmailOTP.query.filter_by(email=email, verified=False).delete()
    EmailOTP.query.filter(EmailOTP.expires_at < now - timedelta(days=1)).delete()  # housekeeping
    record = EmailOTP(email=email, name=name, phone=phone, otp_hash=otp_digest(email, code),
                      expires_at=now + timedelta(minutes=cfg.OTP_TTL_MINUTES))
    db.session.add(record)
    db.session.commit()

    if dev_mode:
        current_app.logger.warning("DEV OTP for %s: %s", email, code)
        return jsonify({"ok": True, "dev": True,
                        "message": "Development mode: the code was printed in the server console."})
    try:
        send_email(email, "Your Free2Work verification code",
                   f"Your Free2Work email verification code is {code}. It expires in {cfg.OTP_TTL_MINUTES} minutes. "
                   "If you did not request this code, ignore this email.")
    except Exception as exc:  # noqa: BLE001 - report delivery failure, never pretend it was sent
        db.session.delete(record)
        db.session.commit()
        current_app.logger.error("OTP delivery failed (%s): %s", type(exc).__name__, exc)
        hint = ""
        if isinstance(exc, smtplib.SMTPAuthenticationError):
            hint = " Gmail rejected the login: use a 16-character App Password (2-Step Verification must be on)."
        elif isinstance(exc, (smtplib.SMTPServerDisconnected, TimeoutError, OSError)):
            hint = " Could not reach the mail server: try MAIL_PORT=465, another network, or check antivirus/firewall."
        return json_error("We could not send the email. Check the SMTP settings and try again." + hint, 503)
    return jsonify({"ok": True, "message": f"A verification code has been sent to your email. It expires in {cfg.OTP_TTL_MINUTES} minutes."})


@bp.post("/api/auth/guest/verify-otp")
@limiter.limit("10 per 10 minutes")
def verify_otp():
    d = request.get_json(silent=True) or {}
    email = valid_email(d.get("email"))
    code = str(d.get("otp") or "").strip()
    if not email:
        return json_error("Please enter a valid email address.")
    record = EmailOTP.query.filter_by(email=email, verified=False).order_by(EmailOTP.created_at.desc()).first()
    if not record:
        return json_error("No active verification code. Please request a new one.")
    if utcnow() > record.expires_at:
        return json_error("Your verification code has expired. Please request a new one.", 410)
    if record.attempts >= cfg.OTP_MAX_ATTEMPTS:
        return json_error("Too many incorrect attempts. Please request a new code.", 429)
    record.attempts += 1
    if not hmac.compare_digest(record.otp_hash, otp_digest(email, code)):
        db.session.commit()
        left = cfg.OTP_MAX_ATTEMPTS - record.attempts
        return json_error(f"Incorrect verification code. {left} attempt(s) left.")

    c = Customer.query.filter_by(email=email).first()
    if not c:
        c = Customer(name=record.name, email=email, phone=record.phone)
        db.session.add(c)
    else:
        c.name, c.phone = record.name, record.phone
    EmailOTP.query.filter_by(email=email).delete()  # a used code can never be reused
    db.session.commit()
    session.clear()
    session["customer_id"] = c.id
    session.permanent = True
    return jsonify({"ok": True, "message": "Your email has been verified.", "customer": _customer_json(c)})


@bp.get("/auth/google")
def google_login():
    google = oauth.create_client("google")
    if not google:
        return redirect(url_for("public.home", auth="unconfigured"))
    redirect_uri = current_app.config["GOOGLE_REDIRECT_URI"] or url_for("auth.google_callback", _external=True)
    return google.authorize_redirect(redirect_uri)


@bp.get("/auth/google/callback")
def google_callback():
    google = oauth.create_client("google")
    if not google:
        return redirect(url_for("public.home", auth="unconfigured"))
    try:
        token = google.authorize_access_token()
        info = token.get("userinfo") or google.userinfo(token=token)
        if not info or not info.get("email_verified") or not info.get("email"):
            raise ValueError("Google email is not verified")
        email = valid_email(info["email"])
        if not email:
            raise ValueError("Invalid Google email")
        c = Customer.query.filter_by(email=email).first()
        if not c:
            c = Customer(name=info.get("name") or email.split("@")[0], email=email,
                         picture=info.get("picture"), google_sub=info.get("sub"))
            db.session.add(c)
        else:
            c.name = info.get("name") or c.name
            c.picture = info.get("picture") or c.picture
            c.google_sub = c.google_sub or info.get("sub")
        db.session.commit()
        session.clear()
        session["customer_id"] = c.id
        session.permanent = True
    except Exception as exc:  # noqa: BLE001
        current_app.logger.warning("Google authentication failed: %s", exc)
        return redirect(url_for("public.home", auth="error"))
    return redirect(url_for("public.home", auth="ok"))


@bp.post("/api/auth/logout")
def logout():
    session.clear()
    return jsonify({"ok": True})
