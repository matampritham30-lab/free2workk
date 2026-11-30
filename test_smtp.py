"""Run:  python test_smtp.py   -> checks your .env SMTP settings without starting Flask."""
from dotenv import load_dotenv
load_dotenv()
import smtplib, sys
from utils import send_email
import os
print("Server:", os.getenv("MAIL_SERVER"), "Port:", os.getenv("MAIL_PORT"), "User:", os.getenv("MAIL_USERNAME"))
to = os.getenv("MAIL_USERNAME")
try:
    send_email(to, "Free2Work SMTP test", "If you can read this, SMTP works.")
    print("SUCCESS: test email sent to", to)
except smtplib.SMTPAuthenticationError as e:
    print("AUTH FAILED:", e, "\n-> Create a new Gmail App Password and put it in MAIL_PASSWORD."); sys.exit(1)
except Exception as e:
    print(type(e).__name__, e, "\n-> Try MAIL_PORT=465, or a different network (hotspot)."); sys.exit(1)
