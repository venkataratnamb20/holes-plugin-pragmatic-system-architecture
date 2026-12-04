import hashlib
import smtplib
from email.message import EmailMessage

import config


def send_email(to, subject, body):
    msg = EmailMessage()
    msg["From"] = config.SMTP_USER
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(config.SMTP_HOST, 587, timeout=10) as smtp:
        smtp.starttls()
        smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
        smtp.send_message(msg)


def format_money(cents):
    return f"{cents / 100:.2f} EUR"


def asset_version(path):
    """Short content hash appended to static URLs so browsers pick up new CSS."""
    with open(path, "rb") as fh:
        return hashlib.sha1(fh.read()).hexdigest()[:8]
