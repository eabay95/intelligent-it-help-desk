from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, StrictBool, StringConstraints, field_serializer, field_validator
from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.api.auth import CurrentProfile, DB, require_technician
from app.api.tickets import TicketID, find_ticket, require_ticket_owner
from app.models.conversation import TicketAssignment, TicketMessage, TicketMessageEmail
from app.models.profile import Profile
from app.models.ticket import Ticket

router = APIRouter(prefix="/tickets", tags=["ticket conversations"])


class MessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
    is_internal: StrictBool = False
    request_id: UUID | None = None

    @field_validator("message")
    @classmethod
    def reject_null_characters(cls, body: str) -> str:
        if "\0" in body:
            raise ValueError("Messages cannot contain null characters.")
        return body


class MessageRead(BaseModel):
    id: UUID
    message: str
    sender_name: str
    sender_role: Literal["employee", "technician"]
    sent_by_you: bool
    is_internal: bool
    created_at: datetime

    @field_serializer("created_at")
    def serialize_timestamp(self, value: datetime) -> str:
        utc_value = value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return utc_value.isoformat(timespec="microseconds").replace("+00:00", "Z")


class MessagePage(BaseModel):
    messages: list[MessageRead]
    has_more: bool


class ConversationRead(BaseModel):
    assigned_technician: str | None
    has_requester: bool
    can_claim: bool
    can_read: bool
    can_send: bool
    can_note: bool
    read_only: bool
    realtime_topic: str | None


def assigned_technician(assignment: TicketAssignment | None, db: Session) -> Profile | None:
    if assignment is None:
        return None
    profile = db.get(Profile, assignment.technician_id)
    return profile if profile and profile.role == "technician" else None


def recipient_for(ticket: Ticket, profile: Profile, technician: Profile | None) -> UUID | None:
    if ticket.requester_id is None or technician is None:
        return None
    if ticket.requester_id == profile.id:
        return technician.id
    if technician.id == profile.id:
        return ticket.requester_id
    return None


def supports_notes(profile: Profile, technician: Profile | None) -> bool:
    return technician is not None and technician.id == profile.id


def serialize_message(message: TicketMessage, sender_name: str, ticket: Ticket, viewer: Profile) -> MessageRead:
    role = "employee" if message.sender_id == ticket.requester_id else "technician"
    return MessageRead(
        id=message.id,
        message=message.body,
        sender_name=sender_name or role.capitalize(),
        sender_role=role,
        sent_by_you=message.sender_id == viewer.id,
        is_internal=message.is_internal,
        created_at=message.created_at,
    )


def read_conversation(ticket: Ticket, profile: Profile, db: Session) -> ConversationRead:
    assignment = db.get(TicketAssignment, ticket.id)
    technician = assigned_technician(assignment, db)
    notes = supports_notes(profile, technician)
    can_read = ticket.requester_id == profile.id or notes
    read_only = ticket.status == "Resolved"
    return ConversationRead(
        assigned_technician=(technician.full_name or "Technician") if technician else None,
        has_requester=ticket.requester_id is not None,
        can_claim=profile.role == "technician" and technician is None and profile.id != ticket.requester_id,
        can_read=can_read,
        can_send=not read_only and recipient_for(ticket, profile, technician) is not None,
        can_note=not read_only and notes,
        read_only=read_only,
        realtime_topic=f"helpdesk:ticket:{ticket.id}:{profile.id}" if can_read and technician else None,
    )


@router.get("/{ticket_id}/conversation", response_model=ConversationRead)
def get_conversation(ticket_id: TicketID, db: DB, profile: CurrentProfile):
    ticket = find_ticket(ticket_id, db)
    if profile.role == "employee":
        require_ticket_owner(ticket, profile)
    return read_conversation(ticket, profile, db)


@router.put("/{ticket_id}/assignment", response_model=ConversationRead)
def claim_ticket(ticket_id: TicketID, db: DB, profile: Annotated[Profile, Depends(require_technician)]):
    ticket = find_ticket(ticket_id, db, for_update=True)
    if ticket.requester_id == profile.id:
        raise HTTPException(409, "A different technician must take this ticket.")
    assignment = db.get(TicketAssignment, ticket_id)
    technician = assigned_technician(assignment, db)
    if technician:
        if technician.id != profile.id:
            raise HTTPException(409, "Another technician is already assigned to this ticket.")
    elif assignment is None:
        db.add(TicketAssignment(ticket_id=ticket_id, technician_id=profile.id))
    else:
        assignment.technician_id = profile.id
    db.commit()
    return read_conversation(find_ticket(ticket_id, db), profile, db)


@router.get("/{ticket_id}/messages", response_model=MessagePage)
def list_messages(
    ticket_id: TicketID,
    db: DB,
    profile: CurrentProfile,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: UUID | None = None,
    after: UUID | None = None,
):
    ticket = find_ticket(ticket_id, db)
    technician = assigned_technician(db.get(TicketAssignment, ticket_id), db)
    notes = supports_notes(profile, technician)
    if not notes:
        require_ticket_owner(ticket, profile)
    if before and after:
        raise HTTPException(422, "Use either a before or an after cursor.")

    visible = [TicketMessage.ticket_id == ticket_id]
    if not notes:
        visible.append(TicketMessage.is_internal.is_(False))
    query = select(TicketMessage, Profile.full_name).join(Profile, Profile.id == TicketMessage.sender_id).where(*visible)
    if cursor := (before or after):
        anchor = db.scalar(select(TicketMessage).where(*visible, TicketMessage.id == cursor))
        if anchor is None:
            raise HTTPException(404, "Message cursor not found.")
        ordering = tuple_(TicketMessage.created_at, TicketMessage.id)
        key = (anchor.created_at, anchor.id)
        query = query.where(ordering > key if after else ordering < key)

    if after:
        query = query.order_by(TicketMessage.created_at, TicketMessage.id)
    else:
        query = query.order_by(TicketMessage.created_at.desc(), TicketMessage.id.desc())
    rows = db.execute(query.limit(limit + 1)).all()
    page = rows[:limit] if after else rows[:limit][::-1]
    return MessagePage(
        messages=[serialize_message(message, name, ticket, profile) for message, name in page],
        has_more=len(rows) > limit,
    )


@router.post("/{ticket_id}/messages", response_model=MessageRead, status_code=201)
def send_message(ticket_id: TicketID, payload: MessageCreate, db: DB, profile: CurrentProfile):
    ticket = find_ticket(ticket_id, db, for_update=True)
    technician = assigned_technician(db.get(TicketAssignment, ticket_id), db)
    notes = supports_notes(profile, technician)
    if not notes:
        require_ticket_owner(ticket, profile)
    if payload.is_internal and not notes:
        raise HTTPException(403, "Only the assigned technician can write internal notes.")

    if payload.request_id:
        existing = db.scalar(select(TicketMessage).where(
            TicketMessage.ticket_id == ticket_id,
            TicketMessage.sender_id == profile.id,
            TicketMessage.request_id == payload.request_id,
        ))
        if existing is not None:
            if existing.body != payload.message or existing.is_internal != payload.is_internal:
                raise HTTPException(409, "This request ID was already used for a different message.")
            return serialize_message(existing, profile.full_name, ticket, profile)

    if ticket.status == "Resolved":
        raise HTTPException(409, "This conversation is read-only until a technician reopens the ticket.")
    recipient = recipient_for(ticket, profile, technician)
    if not payload.is_internal and recipient is None:
        if profile.id == ticket.requester_id:
            raise HTTPException(409, "A technician must be assigned before you can send a message.")
        raise HTTPException(409, "This ticket needs an employee account before you can send a message.")

    message = TicketMessage(id=uuid4(), ticket_id=ticket_id, sender_id=profile.id, body=payload.message,
                            is_internal=payload.is_internal, request_id=payload.request_id)
    db.add(message)
    db.flush()
    if not payload.is_internal:
        db.add(TicketMessageEmail(message_id=message.id, recipient_id=recipient))
    saved = serialize_message(message, profile.full_name, ticket, profile)
    db.commit()
    return saved
