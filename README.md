# Free2Work – Home Services (Customer Module)

Flask + SQLite marketplace front-end for booking home services in Bengaluru: plumbing, electrical, pet care, house cleaning, AC repair, appliance repair, carpentry and painting.

## Quick start
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # Windows: copy .env.example .env
python app.py               # open http://127.0.0.1:5000
```
No SMTP yet? In `.env` set `FLASK_DEBUG=true` and `DEV_PRINT_OTP=true`; the sign-in code is then printed in the terminal. This only works in debug mode, so it can never fake a login in production.

## Features
**Customer**
- Search services, details dialog, verified-only ratings (sample feedback is labelled and never counted)
- Sign in with Google or email OTP (hashed, 5-minute expiry, 5 attempts, 60-second resend cooldown)
- Booking requests with server-side validation: Bengaluru locality list, 6-digit PIN, 3-hour minimum notice, 30-day maximum, service hours 8 AM–8 PM, duplicate-slot and open-request limits
- Dashboard: booking timeline, **reschedule** and cancel Pending requests, notifications (+ mark all read), **saved addresses** (add / delete / reuse in the booking form)
- Reviews only for your own Completed bookings, one per booking
- Booking confirmation email (sent in the background when SMTP is configured)
- Light / dark theme, keyboard-accessible dialogs, responsive layout

**Multilingual assistant** (`chatbot.py` → `/api/chat`): English, Telugu, Kannada, Hindi; Customer and Professional modes; quick replies and buttons that open booking, service details or the dashboard.

**Staff CLI** (until a provider/admin module exists):
```bash
flask --app app list-bookings --status Pending
flask --app app booking-status F2W-1A2B3C4D Confirmed --arrival "Between 2:00 and 3:00 PM"
flask --app app booking-status F2W-1A2B3C4D Completed      # unlocks the review form for that customer
```
Allowed moves: Pending → Confirmed/Cancelled · Confirmed → In Progress/Completed/Cancelled · In Progress → Completed. The customer gets a notification and a timeline entry each time.

## Project layout
```
app.py            app factory, security headers, error handlers, CLI
config.py         settings + business rules (areas, slots, notice, limits)
extensions.py     db, csrf, limiter, oauth
models.py         models, statuses, seed data
utils.py          validation, e-mail, OTP hashing, slot rules, JSON shapes
chatbot.py        multilingual intent engine
routes/           public.py (pages, services, chat) · auth.py · customer.py
templates/ static/   single-page UI (no build step, no inline scripts, strict CSP)
tests/            pytest suite
Dockerfile wsgi.py requirements*.txt .env.example
```

## Tests
```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

## Configuration notes
- **Secrets**: never commit `.env`. If `SECRET_KEY` is missing, a random key is created once in `instance/.secret_key` (fine locally; set it explicitly in deployments).
- **Google OAuth**: add `http://127.0.0.1:5000/auth/google/callback` as an authorised redirect URI, then set `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`. Behind a proxy or custom domain also set `GOOGLE_REDIRECT_URI` and `TRUST_PROXY=1`.
- **Gmail SMTP**: use a Google App Password, not your account password.
- **Existing database**: compatible. The new `booking_event` table is created automatically; bookings made before this version simply have no timeline.
- **PostgreSQL**: `pip install psycopg[binary]`, set `DATABASE_URL=postgresql+psycopg://user:pass@host/free2work`, and add Flask-Migrate before schema changes.
- **Docker**: `docker build -t free2work . && docker run -p 8000:8000 -e SECRET_KEY=... free2work`
- **Production checklist**: HTTPS + `COOKIE_SECURE=true`, a persistent rate-limit store (`RATELIMIT_STORAGE_URI=redis://...`), backups, monitoring, a security review.

## Honest limitations
Customer module only: no provider/admin UI, payments, SMS, maps or live dispatch. Requests stay **Pending** and arrival windows are never promised until staff confirm. The assistant's Professional-mode answers (commission %, payout day, onboarding time) are content from your original `chatbot.py`; make sure they match real policy before launch.
