import re
import secrets
import threading

from flask import Blueprint, current_app, request, jsonify

import config as cfg
from extensions import db
from models import (Address, Booking, BookingEvent, Notification, Review, Service, OPEN_STATUSES, utcnow)
from utils import (json_error, current_customer, login_required, notify, clean_text, parse_slot,
                   booking_json, to_local, send_email, mail_configured)

bp = Blueprint("customer", __name__)
AREAS_LOWER = {a.lower(): a for a in cfg.AREAS}


def _address_fields(d):
    line = clean_text(d.get("address"), 250)
    area = AREAS_LOWER.get(clean_text(d.get("locality"), 100).lower())
    pin = clean_text(d.get("pincode"), 6)
    if len(line) < 8 or not re.fullmatch(r"\d{6}", pin):
        return None, "Enter a complete Bengaluru address and a 6-digit PIN code."
    if not area:
        return None, "This area is not in the initial Bengaluru service coverage. Please choose a listed locality."
    return (line, area, pin), None


def _email_confirmation_async(app, to, subject, body):
    def run():
        try:
            send_email(to, subject, body)
        except Exception as exc:  # noqa: BLE001 - best effort only
            app.logger.info("Booking email not sent: %s", exc)
    threading.Thread(target=run, daemon=True).start()


def _event(b, status, note):
    db.session.add(BookingEvent(booking_id=b.id, status=status, note=note))


@bp.post("/api/bookings")
@login_required
def create_booking():
    d = request.get_json(silent=True) or {}
    c = current_customer()
    try:
        service = db.session.get(Service, int(d.get("service_id")))
    except (TypeError, ValueError):
        service = None
    if not service or not service.active:
        return json_error("Please choose a valid service.")
    fields, err = _address_fields(d)
    if err:
        return json_error(err)
    line, area, pin = fields
    problem = clean_text(d.get("problem"), 1000)
    if len(problem) < 5:
        return json_error("Please describe the service requirement (at least 5 characters).")
    when, err = parse_slot(d.get("date"), d.get("time"))
    if err:
        return json_error(err)

    open_q = Booking.query.filter(Booking.customer_id == c.id, Booking.status.in_(OPEN_STATUSES))
    if open_q.count() >= cfg.MAX_OPEN_BOOKINGS:
        return json_error(f"You already have {cfg.MAX_OPEN_BOOKINGS} open requests. Cancel one or wait for it to complete.")
    if open_q.filter_by(service_id=service.id, booking_at=when).first():
        return json_error("You already have a request for this service at the same time.")

    b = Booking(confirmation="F2W-" + secrets.token_hex(4).upper(), customer_id=c.id, service_id=service.id,
                address_line=line, locality=area, pincode=pin, booking_at=when, problem=problem,
                instructions=clean_text(d.get("instructions"), 500), status="Pending")
    db.session.add(b)
    db.session.flush()
    _event(b, "Pending", "Request received")
    notify(c.id, "Booking request received",
           f"{service.name} request {b.confirmation} is pending professional availability confirmation.", b.id)
    db.session.commit()

    if mail_configured() and not current_app.testing:
        local = to_local(b.booking_at)
        _email_confirmation_async(current_app._get_current_object(), c.email,
                                  f"Free2Work request {b.confirmation} received",
                                  f"Hi {c.name},\n\nWe received your {service.name} request for "
                                  f"{local.strftime('%d %b %Y, %I:%M %p')} in {area}.\n"
                                  "It is Pending until a professional confirms availability. "
                                  f"Reference: {b.confirmation}\n\n- Free2Work")
    return jsonify({"ok": True, "booking": booking_json(b),
                    "message": "Your booking request has been submitted. It is pending confirmation."}), 201


def _own_booking(booking_id):
    return Booking.query.filter_by(id=booking_id, customer_id=current_customer().id).first()


@bp.post("/api/bookings/<int:booking_id>/cancel")
@login_required
def cancel_booking(booking_id):
    b = _own_booking(booking_id)
    if not b:
        return json_error("Booking not found.", 404)
    if b.status != "Pending":
        return json_error("Only pending bookings can be cancelled online.")
    b.status = "Cancelled"
    _event(b, "Cancelled", "Cancelled by you")
    notify(b.customer_id, "Booking cancelled", f"Booking {b.confirmation} has been cancelled.", b.id)
    db.session.commit()
    return jsonify({"ok": True, "message": "Booking cancelled."})


@bp.post("/api/bookings/<int:booking_id>/reschedule")
@login_required
def reschedule_booking(booking_id):
    b = _own_booking(booking_id)
    if not b:
        return json_error("Booking not found.", 404)
    if b.status != "Pending":
        return json_error("Only pending bookings can be rescheduled online.")
    d = request.get_json(silent=True) or {}
    when, err = parse_slot(d.get("date"), d.get("time"))
    if err:
        return json_error(err)
    b.booking_at = when
    local = to_local(when)
    _event(b, "Pending", f"Rescheduled to {local.strftime('%d %b, %I:%M %p')}")
    notify(b.customer_id, "Booking rescheduled",
           f"{b.confirmation} now requests {local.strftime('%d %b %Y, %I:%M %p')}. Still pending confirmation.", b.id)
    db.session.commit()
    return jsonify({"ok": True, "message": "Request rescheduled. It is still pending confirmation.", "booking": booking_json(b)})


@bp.get("/api/dashboard")
@login_required
def dashboard():
    c = current_customer()
    bookings = Booking.query.filter_by(customer_id=c.id).order_by(Booking.created_at.desc()).all()
    addresses = Address.query.filter_by(customer_id=c.id).order_by(Address.id.desc()).all()
    notes = Notification.query.filter_by(customer_id=c.id).order_by(Notification.created_at.desc()).limit(30).all()
    reviews = Review.query.filter_by(customer_id=c.id).order_by(Review.created_at.desc()).all()
    return jsonify({
        "ok": True,
        "bookings": [booking_json(b) for b in bookings],
        "addresses": [{"id": a.id, "label": a.label, "address": a.line1, "locality": a.locality, "pincode": a.pincode} for a in addresses],
        "notifications": [{"id": n.id, "title": n.title, "message": n.message, "read": n.read,
                           "created_at": to_local(n.created_at).strftime("%d %b %Y %I:%M %p")} for n in notes],
        "reviews": [{"id": r.id, "rating": r.rating, "comment": r.comment, "booking": r.booking.confirmation,
                     "service": r.booking.service.name} for r in reviews],
    })


@bp.post("/api/addresses")
@login_required
def save_address():
    c = current_customer()
    d = request.get_json(silent=True) or {}
    fields, err = _address_fields(d)
    if err:
        return json_error(err)
    if Address.query.filter_by(customer_id=c.id).count() >= cfg.MAX_SAVED_ADDRESSES:
        return json_error(f"You can save up to {cfg.MAX_SAVED_ADDRESSES} addresses. Delete one first.")
    line, area, pin = fields
    a = Address(customer_id=c.id, label=clean_text(d.get("label"), 50) or "Home", line1=line, locality=area, pincode=pin)
    db.session.add(a)
    db.session.commit()
    return jsonify({"ok": True, "message": "Address saved."}), 201


@bp.delete("/api/addresses/<int:address_id>")
@login_required
def delete_address(address_id):
    a = Address.query.filter_by(id=address_id, customer_id=current_customer().id).first()
    if not a:
        return json_error("Address not found.", 404)
    db.session.delete(a)
    db.session.commit()
    return jsonify({"ok": True, "message": "Address deleted."})


@bp.post("/api/notifications/<int:notification_id>/read")
@login_required
def mark_read(notification_id):
    n = Notification.query.filter_by(id=notification_id, customer_id=current_customer().id).first()
    if not n:
        return json_error("Notification not found.", 404)
    n.read = True
    db.session.commit()
    return jsonify({"ok": True})


@bp.post("/api/notifications/read-all")
@login_required
def mark_all_read():
    Notification.query.filter_by(customer_id=current_customer().id, read=False).update({"read": True})
    db.session.commit()
    return jsonify({"ok": True})


@bp.post("/api/reviews")
@login_required
def submit_review():
    d = request.get_json(silent=True) or {}
    try:
        bid = int(d.get("booking_id"))
        rating, quality, prof = int(d.get("rating")), int(d.get("quality")), int(d.get("professionalism"))
    except (ValueError, TypeError):
        return json_error("Select a valid booking and ratings.")
    b = _own_booking(bid)
    if not b:
        return json_error("Booking not found.", 404)
    if b.status != "Completed":
        return json_error("You can review only completed bookings.")
    if b.review:
        return json_error("A review has already been submitted for this booking.")
    if any(x not in range(1, 6) for x in (rating, quality, prof)):
        return json_error("Ratings must be between 1 and 5.")
    comment = clean_text(d.get("comment"), 1000)
    if len(comment) < 10:
        return json_error("Please write at least 10 characters of feedback.")
    c = current_customer()
    db.session.add(Review(booking_id=b.id, customer_id=c.id, rating=rating, quality=quality, professionalism=prof,
                          comment=comment, display_name=c.name.split()[0] + (" " + c.name.split()[-1][0] + "." if len(c.name.split()) > 1 else ""),
                          completed_at=to_local(b.booking_at).date()))
    notify(c.id, "Thank you for your review", f"Your feedback for {b.service.name} has been saved.", b.id)
    db.session.commit()
    return jsonify({"ok": True, "message": "Thank you! Your verified booking review has been submitted."}), 201
