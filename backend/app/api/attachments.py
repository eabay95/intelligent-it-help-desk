from datetime import timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select

from app.api.auth import CurrentProfile, DB
from app.api.tickets import TicketID, find_ticket, require_ticket_owner
from app.models.conversation import TicketAssignment, TicketAttachment
from app.models.profile import Profile
from app.services.storage import (
    attachment_path,
    max_attachment_bytes,
    signed_url,
    upload,
    validate_content,
)


router = APIRouter(prefix="/tickets", tags=["ticket attachments"])


class AttachmentRead(BaseModel):
    id: UUID
    filename: str
    content_type: str
    size_bytes: int
    created_at: str
    download_url: str


def authorized(ticket_id: int, db, profile: Profile):
    ticket = find_ticket(ticket_id, db)

    if profile.role == "employee":
        require_ticket_owner(ticket, profile)
    else:
        assignment = db.get(TicketAssignment, ticket_id)
        if not assignment or assignment.technician_id != profile.id:
            raise HTTPException(
                403,
                "Only the assigned technician can access this ticket.",
            )

    return ticket


def read_attachment(row: TicketAttachment) -> AttachmentRead:
    created = row.created_at.astimezone(timezone.utc).isoformat().replace(
        "+00:00",
        "Z",
    )

    return AttachmentRead(
        id=row.id,
        filename=row.filename,
        content_type=row.content_type,
        size_bytes=row.size_bytes,
        created_at=created,
        download_url=(
            f"/tickets/{row.ticket_id}/attachments/{row.id}/download"
        ),
    )


@router.get(
    "/{ticket_id}/attachments",
    response_model=list[AttachmentRead],
)
def list_attachments(
    ticket_id: TicketID,
    db: DB,
    profile: CurrentProfile,
):
    authorized(ticket_id, db, profile)

    rows = db.scalars(
        select(TicketAttachment)
        .where(TicketAttachment.ticket_id == ticket_id)
        .order_by(TicketAttachment.created_at)
    ).all()

    return [read_attachment(row) for row in rows]


@router.post(
    "/{ticket_id}/attachments",
    response_model=AttachmentRead,
    status_code=201,
)
def create_attachment(
    ticket_id: TicketID,
    db: DB,
    profile: CurrentProfile,
    file: UploadFile = File(...),
):
    authorized(ticket_id, db, profile)

    if not file.filename or not file.content_type:
        raise HTTPException(
            422,
            "A named file with a content type is required.",
        )

    data = file.file.read(max_attachment_bytes() + 1)

    if len(data) > max_attachment_bytes():
        raise HTTPException(
            413,
            "Attachment exceeds the configured size limit.",
        )

    try:
        validate_content(file.content_type, data)
    except ValueError as exc:
        raise HTTPException(415, str(exc)) from exc

    attachment_id = uuid4()

    row = TicketAttachment(
        id=attachment_id,
        ticket_id=ticket_id,
        uploaded_by=profile.id,
        storage_path=attachment_path(
            ticket_id,
            attachment_id,
            file.filename,
        ),
        filename=file.filename[:255],
        content_type=file.content_type,
        size_bytes=len(data),
    )

    try:
        upload(row.storage_path, row.content_type, data)
        db.add(row)
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            503,
            "Attachment storage is unavailable.",
        ) from exc

    return read_attachment(row)


@router.get(
    "/{ticket_id}/attachments/{attachment_id}/download",
)
def download_attachment(
    ticket_id: TicketID,
    attachment_id: UUID,
    db: DB,
    profile: CurrentProfile,
):
    authorized(ticket_id, db, profile)

    row = db.scalar(
        select(TicketAttachment).where(
            TicketAttachment.id == attachment_id,
            TicketAttachment.ticket_id == ticket_id,
        )
    )

    if row is None:
        raise HTTPException(404, "Attachment not found.")

    try:
        return {
            "url": signed_url(row.storage_path),
            "filename": row.filename,
            "content_type": row.content_type,
        }
    except Exception as exc:
        raise HTTPException(
            503,
            "Attachment storage is unavailable.",
        ) from exc