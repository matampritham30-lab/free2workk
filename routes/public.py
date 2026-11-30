from datetime import datetime, timedelta, date, time
from collections import defaultdict

from flask import Blueprint, render_template, request, jsonify
from flask_wtf.csrf import generate_csrf

import config as cfg
from extensions import db, limiter
from models import Service, Review, Booking, SAMPLE_REVIEWS
from utils import json_error, TZ, to_local
import chatbot

bp = Blueprint("public", __name__)


@bp.get("/")
def home():
    return render_template("index.html", areas=cfg.AREAS)


@bp.get("/api/csrf")
def csrf_token():
    return jsonify({"ok": True, "token": generate_csrf()})


@bp.get("/api/services")
def api_services():
    rows = (db.session.query(Review, Booking.service_id).join(Booking, Review.booking_id == Booking.id)
            .order_by(Review.created_at.desc()).all())
    verified = defaultdict(list)
    for review, service_id in rows:
        verified[service_id].append(review)

    result = []
    for s in Service.query.filter_by(active=True).order_by(Service.id).all():
        real = verified.get(s.id, [])
        sample = [x for x in SAMPLE_REVIEWS if x["service"] == s.slug]
        result.append({
            "id": s.id, "slug": s.slug, "name": s.name, "description": s.description,
            "price_from": s.price_from, "duration": s.duration, "icon": s.icon,
            # Rating is computed from verified reviews only; no invented default.
            "rating": round(sum(r.rating for r in real) / len(real), 1) if real else None,
            "review_count": len(real),
            "reviews": [{"name": r.display_name, "rating": r.rating, "comment": r.comment,
                         "date": to_local(r.created_at).strftime("%d %b %Y"), "verified": True} for r in real[:5]]
                       + [dict(x, verified=False, sample=True) for x in sample],
        })
    return jsonify({"ok": True, "services": result, "areas": cfg.AREAS,
                    "rules": {"min_notice_hours": cfg.MIN_NOTICE_HOURS, "max_advance_days": cfg.MAX_ADVANCE_DAYS}})


@bp.get("/api/availability")
def availability():
    now = datetime.now(TZ)
    try:
        selected = date.fromisoformat(request.args.get("date", ""))
    except ValueError:
        return json_error("Choose a valid booking date.")
    if selected > now.date() + timedelta(days=cfg.MAX_ADVANCE_DAYS):
        return jsonify({"ok": True, "slots": [], "notice": f"Bookings open up to {cfg.MAX_ADVANCE_DAYS} days ahead."})
    slots = []
    for hour in cfg.SLOT_HOURS:
        dt = datetime.combine(selected, time(hour), TZ)
        if dt >= now + timedelta(hours=cfg.MIN_NOTICE_HOURS):
            slots.append({"value": dt.strftime("%H:%M"), "label": dt.strftime("%I:%M %p").lstrip("0")})
    return jsonify({"ok": True, "slots": slots,
                    "notice": "These are request windows, not a guarantee. A booking stays Pending until a professional confirms availability."})


@bp.post("/api/chat")
@limiter.limit("40 per minute")
def chat():
    data = request.get_json(silent=True) or {}
    message = str(data.get("message") or "")[:500]
    language = data.get("language") if data.get("language") in chatbot.LANGUAGES else "en"
    role = "worker" if data.get("role") == "worker" else "customer"
    return jsonify({"ok": True, **chatbot.process_chat_message(message, language, role)})


@bp.get("/health")
def health():
    try:
        db.session.execute(db.text("SELECT 1"))
        return jsonify({"status": "ok"})
    except Exception:
        return jsonify({"status": "database unavailable"}), 503
