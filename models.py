"""Database models and seed data for Free2Work (customer module)."""
from datetime import datetime, timezone

from extensions import db

# Booking lifecycle. Customers can only cancel Pending requests; the other
# transitions are made by staff through the CLI (see app.py) until a provider/admin module exists.
STATUSES = ["Pending", "Confirmed", "In Progress", "Completed", "Cancelled"]
TRANSITIONS = {
    "Pending": {"Confirmed", "Cancelled"},
    "Confirmed": {"In Progress", "Completed", "Cancelled"},
    "In Progress": {"Completed"},
    "Completed": set(),
    "Cancelled": set(),
}
OPEN_STATUSES = ("Pending", "Confirmed")
ARRIVAL_UNCONFIRMED = "Shared after professional availability is confirmed"


def utcnow():
    """Naive UTC timestamp (keeps the existing SQLite schema compatible)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Customer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(254), unique=True, nullable=False, index=True)
    phone = db.Column(db.String(20))
    picture = db.Column(db.String(500))
    google_sub = db.Column(db.String(255), unique=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    bookings = db.relationship("Booking", backref="customer", lazy=True, cascade="all, delete-orphan")


class Service(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(80), unique=True, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=False)
    price_from = db.Column(db.Integer, nullable=False)
    duration = db.Column(db.String(80))
    icon = db.Column(db.String(20))
    image_url = db.Column(db.String(500))
    active = db.Column(db.Boolean, default=True)


class Address(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)
    label = db.Column(db.String(50))
    line1 = db.Column(db.String(250), nullable=False)
    locality = db.Column(db.String(100), nullable=False)
    pincode = db.Column(db.String(6), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)


class Booking(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    confirmation = db.Column(db.String(20), unique=True, nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)
    service_id = db.Column(db.Integer, db.ForeignKey("service.id"), nullable=False)
    address_line = db.Column(db.String(250), nullable=False)
    locality = db.Column(db.String(100), nullable=False)
    pincode = db.Column(db.String(6), nullable=False)
    booking_at = db.Column(db.DateTime, nullable=False)  # naive UTC
    problem = db.Column(db.Text, nullable=False)
    instructions = db.Column(db.Text)
    status = db.Column(db.String(30), default="Pending", nullable=False)
    estimated_arrival = db.Column(db.String(160), default=ARRIVAL_UNCONFIRMED)
    created_at = db.Column(db.DateTime, default=utcnow)
    service = db.relationship("Service")
    review = db.relationship("Review", backref="booking", uselist=False, cascade="all, delete-orphan")
    events = db.relationship("BookingEvent", backref="booking", cascade="all, delete-orphan",
                             order_by="BookingEvent.id")


class BookingEvent(db.Model):
    """Timeline entry shown to the customer (created, rescheduled, confirmed, ...)."""
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("booking.id"), nullable=False, index=True)
    status = db.Column(db.String(30), nullable=False)
    note = db.Column(db.String(250))
    created_at = db.Column(db.DateTime, default=utcnow)


class Review(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("booking.id"), unique=True, nullable=False)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False)
    rating = db.Column(db.Integer, nullable=False)
    quality = db.Column(db.Integer, nullable=False)
    professionalism = db.Column(db.Integer, nullable=False)
    comment = db.Column(db.Text, nullable=False)
    display_name = db.Column(db.String(120), nullable=False)
    completed_at = db.Column(db.Date, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)


class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("booking.id"))
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.String(500), nullable=False)
    kind = db.Column(db.String(40), default="booking")
    read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)


class EmailOTP(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(254), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(20), nullable=False)
    otp_hash = db.Column(db.String(128), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    attempts = db.Column(db.Integer, default=0)
    verified = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)


SERVICES = [
    ("plumbing", "Plumbing", "Tap leaks, pipe repairs, bathroom fittings and drain issues handled with care.", 399, "45–90 min", "🔧"),
    ("electrical", "Electrical Services", "Safe wiring checks, fan installation, switchboards and everyday electrical repairs.", 449, "45–90 min", "⚡"),
    ("pet-care", "Pet Care", "Trusted help with pet sitting, walking, feeding and friendly at-home care.", 299, "1–3 hours", "🐾"),
    ("house-cleaning", "House Cleaning", "Kitchen, bathroom, deep-clean and full-home cleaning options.", 699, "2–5 hours", "🧹"),
    ("ac-repair", "AC Repair & Servicing", "AC inspection, filter cleaning, servicing and common cooling repairs.", 499, "60–120 min", "❄️"),
    ("appliance-repair", "Appliance Repair", "Diagnosis and repair for washing machines, refrigerators and other appliances.", 399, "60–120 min", "🛠️"),
    ("carpentry", "Carpentry", "Door, shelf, furniture and fixture repairs with neat finishing.", 449, "60–120 min", "🪚"),
    ("painting", "Painting", "Wall touch-ups, room painting and colour refresh projects.", 999, "Quote-based", "🎨"),
]

# Clearly labelled in the UI as sample feedback; never counted in the verified rating.
SAMPLE_REVIEWS = [
    {"service": "plumbing", "name": "Ananya R.", "rating": 5, "comment": "Quick response and the leaking tap was fixed neatly. The estimate was explained before work began.", "date": "12 Oct 2026"},
    {"service": "electrical", "name": "Kiran M.", "rating": 5, "comment": "Careful fan installation and clear communication throughout.", "date": "08 Oct 2026"},
    {"service": "house-cleaning", "name": "Meera S.", "rating": 4, "comment": "The team did a thorough kitchen and bathroom clean. Good attention to detail.", "date": "02 Oct 2026"},
    {"service": "ac-repair", "name": "Rahul P.", "rating": 5, "comment": "AC servicing was explained step by step and the cooling improved.", "date": "28 Sep 2026"},
    {"service": "pet-care", "name": "Divya N.", "rating": 5, "comment": "Very kind with our dog and followed the care instructions carefully.", "date": "20 Sep 2026"},
]


def seed_services():
    """Insert any missing service categories (safe to call on every start)."""
    existing = {s.slug for s in Service.query.all()}
    added = 0
    for slug, name, desc, price, duration, icon in SERVICES:
        if slug not in existing:
            db.session.add(Service(slug=slug, name=name, description=desc, price_from=price, duration=duration, icon=icon))
            added += 1
    if added:
        db.session.commit()
    return added
