"""Free2Work - Home Services (customer module). Run with:  python app.py"""
import logging
import os

import click
from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_wtf.csrf import CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix

load_dotenv()

import config as cfg  # noqa: E402  (after load_dotenv so env vars are visible)
from extensions import db, csrf, limiter, oauth  # noqa: E402
from models import Booking, BookingEvent, Service, STATUSES, TRANSITIONS, ARRIVAL_UNCONFIRMED, seed_services  # noqa: E402
from utils import notify  # noqa: E402


def create_app(config_object=None):
    app = Flask(__name__, instance_path=cfg.INSTANCE_DIR)
    app.config.from_object(config_object or cfg.Config)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = cfg.load_secret_key()
    os.makedirs(app.instance_path, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if app.config.get("TRUST_PROXY"):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    db.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    oauth.init_app(app)
    if app.config.get("GOOGLE_CLIENT_ID") and app.config.get("GOOGLE_CLIENT_SECRET"):
        oauth.register(name="google", client_id=app.config["GOOGLE_CLIENT_ID"],
                       client_secret=app.config["GOOGLE_CLIENT_SECRET"],
                       server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
                       client_kwargs={"scope": "openid email profile"})

    from routes import public, auth, customer
    app.register_blueprint(public.bp)
    app.register_blueprint(auth.bp)
    app.register_blueprint(customer.bp)

    register_hooks(app)
    register_cli(app)
    with app.app_context():
        db.create_all()
        seed_services()
    return app


def register_hooks(app):
    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("Permissions-Policy", "geolocation=(), camera=(), microphone=()")
        resp.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; img-src 'self' data: https://lh3.googleusercontent.com; "
                                "script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        if app.config.get("SESSION_COOKIE_SECURE"):
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    def err(status, message):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "message": message}), status
        return message, status

    @app.errorhandler(CSRFError)
    def csrf_error(_):
        return err(400, "Your session expired. Please retry.")

    @app.errorhandler(404)
    def not_found(_):
        return err(404, "Not found.")

    @app.errorhandler(405)
    def bad_method(_):
        return err(405, "Method not allowed.")

    @app.errorhandler(413)
    def too_large(_):
        return err(413, "Request too large.")

    @app.errorhandler(429)
    def rate_limited(_):
        return err(429, "Too many requests. Please wait a moment and try again.")

    @app.errorhandler(500)
    def server_error(_):
        db.session.rollback()
        return err(500, "Something went wrong on our side. Please try again.")


def register_cli(app):
    """Staff tools until a provider/admin module exists. Usage: flask --app app <command>"""

    @app.cli.command("list-bookings")
    @click.option("--status", type=click.Choice(STATUSES), default=None)
    def list_bookings(status):
        q = Booking.query.order_by(Booking.created_at.desc())
        if status:
            q = q.filter_by(status=status)
        for b in q.limit(50):
            click.echo(f"{b.confirmation}  {b.status:<11} {b.service.name:<22} {b.locality:<16} {b.booking_at:%Y-%m-%d %H:%M} UTC")

    @app.cli.command("booking-status")
    @click.argument("confirmation")
    @click.argument("status", type=click.Choice(STATUSES))
    @click.option("--arrival", default=None, help='Arrival window shown to the customer, e.g. "Between 2:00 and 3:00 PM"')
    def booking_status(confirmation, status, arrival):
        """Move a booking along its lifecycle (e.g. Pending -> Confirmed -> Completed)."""
        b = Booking.query.filter_by(confirmation=confirmation.upper()).first()
        if not b:
            raise click.ClickException("Booking not found.")
        if status not in TRANSITIONS[b.status]:
            raise click.ClickException(f"Cannot move {b.status} -> {status}. Allowed: {sorted(TRANSITIONS[b.status]) or 'none'}")
        b.status = status
        if status == "Confirmed":
            b.estimated_arrival = arrival or ARRIVAL_UNCONFIRMED
        db.session.add(BookingEvent(booking_id=b.id, status=status, note=arrival if status == "Confirmed" and arrival else "Updated by Free2Work"))
        notify(b.customer_id, f"Booking {status.lower()}", f"{b.service.name} request {b.confirmation} is now {status}.", b.id)
        db.session.commit()
        click.echo(f"{b.confirmation}: {status}")

    @app.cli.command("seed")
    def seed():
        click.echo(f"Added {seed_services()} service(s).")


if __name__ == "__main__":
    application = create_app()
    application.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=application.config["DEBUG"])
