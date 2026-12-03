from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.ticket import Base, utc_now


class TicketAssignment(Base):
    __tablename__ = "ticket_assignments"

    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True)
    technician_id: Mapped[UUID] = mapped_column(ForeignKey("profiles.id", ondelete="RESTRICT"))


class TicketMessage(Base):
    __tablename__ = "ticket_messages"
    __table_args__ = (
        Index("ix_ticket_messages_thread", "ticket_id", "created_at", "id"),
        UniqueConstraint("ticket_id", "sender_id", "request_id", name="uq_ticket_message_request"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"))
    sender_id: Mapped[UUID] = mapped_column(ForeignKey("profiles.id", ondelete="RESTRICT"))
    body: Mapped[str] = mapped_column(Text)
    is_internal: Mapped[bool] = mapped_column(default=False, server_default=false())
    request_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class TicketMessageEmail(Base):
    __tablename__ = "ticket_message_emails"
    __table_args__ = (Index("ix_ticket_message_emails_due", "sent_at", "next_attempt_at"),)

    message_id: Mapped[UUID] = mapped_column(ForeignKey("ticket_messages.id", ondelete="CASCADE"), primary_key=True)
    recipient_id: Mapped[UUID] = mapped_column(ForeignKey("profiles.id", ondelete="RESTRICT"))
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class TicketAttachment(Base):
    __tablename__ = "ticket_attachments"
    __table_args__ = (
        Index("ix_ticket_attachments_ticket", "ticket_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE")
    )
    uploaded_by: Mapped[UUID] = mapped_column(
        ForeignKey("profiles.id", ondelete="RESTRICT")
    )
    storage_path: Mapped[str] = mapped_column(String(300), unique=True)
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
    )

class ClassificationFeedback(Base):
    __tablename__ = "classification_feedback"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )
    ticket_id: Mapped[int] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"),
        index=True,
    )
    original_category: Mapped[str] = mapped_column(String(40))
    corrected_category: Mapped[str] = mapped_column(String(40))
    original_model_version: Mapped[str | None] = mapped_column(Text)
    original_confidence: Mapped[float | None]
    reviewer_id: Mapped[UUID] = mapped_column(
        ForeignKey("profiles.id", ondelete="RESTRICT")
    )
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
    )
    approved: Mapped[bool] = mapped_column(
        default=False,
        server_default=false(),
    )
    prediction_correct: Mapped[bool] = mapped_column(
        default=False,
        server_default=false(),
    )
    exported_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )

class TroubleshootingDecision(Base):
    __tablename__ = "troubleshooting_decisions"

    ticket_id: Mapped[int] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True
    )
    suggestion_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    accepted: Mapped[bool] = mapped_column(nullable=False)
    technician_id: Mapped[UUID] = mapped_column(
        ForeignKey("profiles.id", ondelete="RESTRICT")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )
    