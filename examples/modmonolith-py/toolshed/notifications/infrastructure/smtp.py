"""SMTP delivery of outbox messages. Configuration comes from the environment, never from code."""

from __future__ import annotations

import os
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage

from toolshed.notifications.infrastructure.outbox import OutgoingMessage


@dataclass(frozen=True)
class SmtpSettings:
    host: str
    port: int
    username: str
    password: str
    sender: str

    @classmethod
    def from_env(cls) -> SmtpSettings:
        return cls(
            host=os.environ.get("TOOLSHED_SMTP_HOST", "localhost"),
            port=int(os.environ.get("TOOLSHED_SMTP_PORT", "587")),
            username=os.environ.get("TOOLSHED_SMTP_USER", ""),
            password=os.environ.get("TOOLSHED_SMTP_PASSWORD", ""),
            sender=os.environ.get("TOOLSHED_SMTP_SENDER", "library@toolshed.invalid"),
        )


class SmtpSender:
    def __init__(self, settings: SmtpSettings) -> None:
        self._settings = settings

    def send(self, message: OutgoingMessage) -> None:
        email = EmailMessage()
        email["From"] = self._settings.sender
        email["To"] = message.email
        email["Subject"] = message.subject
        email.set_content(message.body)
        with smtplib.SMTP(self._settings.host, self._settings.port, timeout=10) as smtp:
            smtp.starttls()
            if self._settings.username:
                smtp.login(self._settings.username, self._settings.password)
            smtp.send_message(email)
