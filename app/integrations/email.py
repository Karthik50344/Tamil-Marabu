"""Outbound email abstraction. Message bodies containing tokens are never logged."""
import asyncio
import logging
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage

from app.core.config import get_settings

log = logging.getLogger("app.email")


@dataclass
class Outbound:
    to: str
    template: str
    subject: str
    body: str


@dataclass
class OutboxSender:
    """Test sender: keeps messages in memory."""
    messages: list[Outbound] = field(default_factory=list)

    async def send(self, msg: Outbound) -> None:
        self.messages.append(msg)


class ConsoleSender:
    async def send(self, msg: Outbound) -> None:
        log.info("email_queued", extra={"template": msg.template})  # recipient and body intentionally not logged


class SmtpSender:
    async def send(self, msg: Outbound) -> None:
        s = get_settings()
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = s.email_from, msg.to, msg.subject
        m.set_content(msg.body)

        def _send() -> None:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=10) as smtp:
                smtp.starttls()
                if s.smtp_user:
                    smtp.login(s.smtp_user, s.smtp_password)
                smtp.send_message(m)

        await asyncio.to_thread(_send)


outbox = OutboxSender()


def get_email_sender():
    backend = get_settings().email_backend
    return {"console": ConsoleSender(), "smtp": SmtpSender(), "outbox": outbox}[backend]
