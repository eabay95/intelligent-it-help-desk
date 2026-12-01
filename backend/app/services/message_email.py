import asyncio
import logging
import os
import smtplib
import ssl
from urllib.parse import urljoin
from dataclasses import dataclass
from datetime import timedelta
from email.headerregistry import Address
from email.message import EmailMessage
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.conversation import TicketAssignment, TicketMessage, TicketMessageEmail
from app.models.profile import Profile
from app.models.ticket import Ticket, utc_now

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SmtpSettings:
    host: str
    port: int
    sender: str
    security: str
    username: str | None = None
    password: str | None = None


def smtp_settings() -> SmtpSettings | None:
    host = os.getenv("SMTP_HOST", "").strip()
    if not host:
        return None
    security = os.getenv("SMTP_SECURITY", "starttls").strip().lower()
    if security not in ("starttls", "ssl", "none"):
        raise ValueError("SMTP_SECURITY must be starttls, ssl, or none.")
    if security == "none" and host not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Use SSL or STARTTLS for a remote SMTP server.")
    sender = os.getenv("SMTP_FROM", "").strip()
    if not sender:
        raise ValueError("Set SMTP_FROM to the SMTP sender's email address.")
    Address(addr_spec=sender)
    username = os.getenv("SMTP_USERNAME") or None
    password = os.getenv("SMTP_PASSWORD") or None
    if bool(username) != bool(password):
        raise ValueError("Set both SMTP_USERNAME and SMTP_PASSWORD for an authenticated SMTP server.")
    return SmtpSettings(host, int(os.getenv("SMTP_PORT") or (465 if security == "ssl" else 587)),
                        sender, security, username, password)


def confirmed_email(db: Session, recipient_id: UUID) -> str | None:
    return db.scalar(text("""
        SELECT email FROM auth.users WHERE id = :id AND email_confirmed_at IS NOT NULL
    """), {"id": recipient_id})


def can_receive(db: Session, ticket: Ticket, recipient: Profile) -> bool:
    if recipient.id == ticket.requester_id:
        return True
    assignment = db.get(TicketAssignment, ticket.id)
    return recipient.role == "technician" and assignment is not None and assignment.technician_id == recipient.id


def send_email(settings: SmtpSettings, to: str, ticket: Ticket, message: TicketMessage, sender: str) -> None:
    email = EmailMessage()
    email["From"] = Address(addr_spec=settings.sender)
    email["To"] = Address(addr_spec=to)
    email["Subject"] = f"New message on Help Desk ticket #{ticket.id}"
    email["Message-ID"] = f"<helpdesk-ticket-message-{message.id}@{email['From'].addresses[0].domain}>"
    app_url = os.getenv("APP_URL", "").strip().rstrip("/")
    conversation_url = (
        urljoin(f"{app_url}/", f"tickets/{ticket.id}")
        if app_url
        else ""
    )

    sender_role = (
        "Employee"
        if message.sender_id == ticket.requester_id
        else "Technician"
    )

    link_line = (
        f"Open the ticket conversation: {conversation_url}\n"
        if conversation_url
        else "Open the Help Desk to view the conversation.\n"
    )

    email.set_content(
        f"A new public message was received on Help Desk ticket #{ticket.id}.\n"
        f"Title: {ticket.title}\n"
        f"Status: {ticket.status}\n"
        f"Sender: {sender}\n"
        f"Sender role: {sender_role}\n\n"
        f"{link_line}\n"
        "Message contents are intentionally omitted from email for privacy.\n"
    )
    context = ssl.create_default_context()
    connection = (smtplib.SMTP_SSL(settings.host, settings.port, timeout=10, context=context)
                  if settings.security == "ssl" else smtplib.SMTP(settings.host, settings.port, timeout=10))
    with connection:
        if settings.security == "starttls":
            connection.starttls(context=context)
        if settings.username is not None:
            connection.login(settings.username, settings.password)
        connection.send_message(email)


def deliver_one_email(engine: Engine, settings: SmtpSettings) -> bool:
    with Session(engine) as db, db.begin():
        queued = db.scalar(
            select(TicketMessageEmail)
            .where(TicketMessageEmail.sent_at.is_(None), TicketMessageEmail.next_attempt_at <= utc_now())
            .order_by(TicketMessageEmail.next_attempt_at, TicketMessageEmail.message_id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if queued is None:
            return False

        message = db.get(TicketMessage, queued.message_id)
        ticket = db.get(Ticket, message.ticket_id)
        recipient = db.get(Profile, queued.recipient_id)
        if message.is_internal or not can_receive(db, ticket, recipient):
            db.delete(queued)
            return True

        sender = db.get(Profile, message.sender_id)
        sender_name = sender.full_name or ("Employee" if sender.id == ticket.requester_id else "Technician")
        address = confirmed_email(db, recipient.id)
        try:
            if not address:
                raise ValueError("The recipient has no confirmed email address.")
            send_email(settings, address, ticket, message, sender_name)
        except (OSError, ValueError, smtplib.SMTPException) as exc:
            queued.attempts += 1
            delay = min(3600, 30 * 2 ** min(queued.attempts - 1, 7))
            queued.next_attempt_at = utc_now() + timedelta(seconds=delay)
            logger.warning("Ticket email %s will retry (%s).", queued.message_id, type(exc).__name__)
        else:
            queued.sent_at = utc_now()
        return True


async def deliver_message_emails(engine: Engine, settings: SmtpSettings, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            if await asyncio.to_thread(deliver_one_email, engine, settings):
                continue
        except SQLAlchemyError as exc:
            logger.warning("Ticket email queue is unavailable (%s).", type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            continue
