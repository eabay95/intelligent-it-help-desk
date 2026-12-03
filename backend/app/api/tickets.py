from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from sqlalchemy import select, update, delete
from sqlalchemy.orm import Session
from hashlib import sha256

from fastapi import Body
from app.models.conversation import TroubleshootingDecision

from app.api.auth import CurrentProfile, DB, require_employee, require_technician
from app.api.schemas import Category, Priority, Status, TicketCreate, TicketDetails, TicketRead, TicketUpdate
from app.models.profile import Profile
from app.models.ticket import Ticket, utc_now
from app.services.classifier import classify_ticket
from app.services.troubleshooting import find_troubleshooting_article, recommend_steps
from app.services.routing import TEAMS, initial_priority
from app.models.conversation import ClassificationFeedback

router = APIRouter(prefix="/tickets", tags=["tickets"])
TicketID = Annotated[int, Path(gt=0, le=2_147_483_647)]
Employee = Annotated[Profile, Depends(require_employee)]


def find_ticket(ticket_id: int, db: Session, *, for_update: bool = False) -> Ticket:
    query = select(Ticket).where(Ticket.id == ticket_id)
    ticket = db.scalar(query.with_for_update() if for_update else query)
    if ticket is None:
        raise HTTPException(404, "Ticket not found.")
    return ticket


def require_ticket_owner(ticket: Ticket, profile: Profile) -> None:
    if ticket.requester_id != profile.id:
        raise HTTPException(403, "You do not have access to this ticket.")


def refresh_classification(ticket_id: int, details: TicketDetails, source: str, db: Session) -> None:
    if source == "manual":
        return
    prediction = classify_ticket(details.title, details.description)
    if prediction is None:
        return

    db.execute(
        update(Ticket)
        .where(
            Ticket.id == ticket_id,
            Ticket.classification_source == source,
            Ticket.title == details.title,
            Ticket.description == details.description,
        )
        .values(
            category=prediction.category,
            recommended_team=TEAMS[prediction.category],
            classification_source="model",
            classification_confidence=prediction.confidence,
            classification_model_version=prediction.model_version,
        )
    )
    db.commit()


@router.post("", response_model=TicketRead, status_code=201)
def create_ticket(
    payload: TicketCreate,
    db: DB,
    employee: Employee,
):
    ticket = Ticket(
        title=payload.title,
        description=payload.description,
        requester_id=employee.id,
        category="Unclassified",
        priority=initial_priority(payload.impact, payload.urgency, f"{payload.title}\n{payload.description}"),
        recommended_team=TEAMS["Unclassified"],
        status="Open",
        classification_source="fallback",
    )
    db.add(ticket)
    db.flush()
    ticket_id = ticket.id
    db.commit()
    refresh_classification(ticket_id, payload, "fallback", db)
    return find_ticket(ticket_id, db)


@router.get("", response_model=list[TicketRead])
def list_tickets(
    db: DB,
    profile: CurrentProfile,
    status: Status | None = None,
    category: Category | None = None,
    priority: Priority | None = None,
):
    query = select(Ticket).order_by(Ticket.id.desc())
    if profile.role == "employee":
        query = query.where(Ticket.requester_id == profile.id)
    for field, value in (
        (Ticket.status, status),
        (Ticket.category, category),
        (Ticket.priority, priority),
    ):
        if value is not None:
            query = query.where(field == value)
    return db.scalars(query).all()


@router.get("/{ticket_id}", response_model=TicketRead)
def get_ticket(ticket_id: TicketID, db: DB, profile: CurrentProfile):
    ticket = find_ticket(ticket_id, db)
    if profile.role == "employee":
        require_ticket_owner(ticket, profile)
    return ticket


@router.put("/{ticket_id}/details", response_model=TicketRead)
def update_ticket_details(ticket_id: TicketID, payload: TicketDetails, db: DB, employee: Employee):
    ticket = find_ticket(ticket_id, db)
    require_ticket_owner(ticket, employee)
    source = db.scalar(
        update(Ticket)
        .where(Ticket.id == ticket_id, Ticket.requester_id == employee.id, Ticket.status.in_(("Open", "In Progress")))
        .values(title=payload.title, description=payload.description)
        .returning(Ticket.classification_source)
    )
    if source is None:
        raise HTTPException(409, "Refresh your tickets. Only open or in-progress tickets can be edited.")
    db.commit()
    refresh_classification(ticket_id, payload, source, db)
    return find_ticket(ticket_id, db)


@router.post("/{ticket_id}/reopen", response_model=TicketRead, dependencies=[Depends(require_technician)])
def reopen_ticket(ticket_id: TicketID, db: DB):
    ticket = find_ticket(ticket_id, db)
    reopened_id = db.scalar(
        update(Ticket)
        .where(Ticket.id == ticket_id, Ticket.status == "Resolved")
        .values(status="Open", resolved_at=None)
        .returning(Ticket.id)
    )
    if reopened_id is None:
        raise HTTPException(409, "Refresh your tickets. Only resolved tickets can be reopened.")
    db.commit()
    db.refresh(ticket)
    return ticket


@router.patch(
    "/{ticket_id}", response_model=TicketRead, dependencies=[Depends(require_technician)]
)
def update_ticket(
    ticket_id: TicketID,
    payload: TicketUpdate,
    db: DB,
    technician: Annotated[Profile, Depends(require_technician)],
):
    ticket = find_ticket(ticket_id, db)
    if (
        payload.category is not None
        and payload.category != ticket.category
        and ticket.classification_source == "model"
    ):
        db.add(
            ClassificationFeedback(
                ticket_id=ticket.id,
                original_category=ticket.category,
                corrected_category=payload.category,
                original_model_version=ticket.classification_model_version,
                original_confidence=ticket.classification_confidence,
                reviewer_id=technician.id,
            )
        )
    if payload.status == "Resolved" and ticket.status != "Resolved":
        ticket.resolved_at = utc_now()
    elif payload.status is not None and payload.status != "Resolved":
        ticket.resolved_at = None
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(ticket, field, value)
    if payload.category is not None:
        ticket.classification_source = "manual"
        ticket.recommended_team = TEAMS[payload.category]
        ticket.classification_confidence = None
        ticket.classification_model_version = None
    db.commit()
    db.refresh(ticket)
    return ticket

@router.delete(
    "/{ticket_id}",
    status_code=204,
    dependencies=[Depends(require_technician)],
    responses={
        401: {"description": "Valid access token required"},
        403: {"description": "Technician access required"},
        404: {"description": "Ticket not found"},
    },
)
def delete_ticket(ticket_id: TicketID, db: DB) -> Response:
    deleted_id = db.scalar(delete(Ticket).where(Ticket.id == ticket_id).returning(Ticket.id))
    if deleted_id is None:
        raise HTTPException(404, "Ticket not found.")
    db.commit()
    return Response(status_code=204)

@router.get(
    "/{ticket_id}/troubleshooting",
    dependencies=[Depends(require_technician)],
)
def get_ticket_troubleshooting(ticket_id: TicketID, db: DB):
    ticket = find_ticket(ticket_id, db)
    article = find_troubleshooting_article(ticket.title, ticket.description, ticket.category)
    suggestions = []
    reviews = {}

    if article:
        suggestions = recommend_steps(ticket.title, ticket.description, article["guidance"])
    if suggestions:
        saved = db.scalars(
            select(TroubleshootingDecision).where(TroubleshootingDecision.ticket_id == ticket.id)
        ).all()
        decisions = {row.suggestion_id: row.accepted for row in saved}
        for step in suggestions:
            key = suggestion_id_for(article["source_id"], step)
            reviews[step] = {"id": key, "accepted": decisions.get(key)}

    return {"article": article, "suggestions": suggestions, "reviews": reviews}

def suggestion_id_for(source_id: str, step: str) -> str:
    return sha256(f"{source_id}\n{step}".encode("utf-8")).hexdigest()


@router.put("/{ticket_id}/troubleshooting/{suggestion_id}")
def save_troubleshooting_decision(
    ticket_id: TicketID,
    suggestion_id: str,
    db: DB,
    technician: Annotated[Profile, Depends(require_technician)],
    accepted: Annotated[bool, Body(embed=True, strict=True)],
):
    ticket = find_ticket(ticket_id, db, for_update=True)
    article = find_troubleshooting_article(
        ticket.title, ticket.description, ticket.category
    )

    valid_ids = set()
    if article:
        for line in article["guidance"].splitlines():
            number, separator, step = line.partition(". ")
            if separator and number.isdigit():
                valid_ids.add(suggestion_id_for(article["source_id"], step))

    if suggestion_id not in valid_ids:
        raise HTTPException(404, "Suggestion not found for this ticket.")

    decision = db.get(TroubleshootingDecision, (ticket.id, suggestion_id))
    if decision is None:
        decision = TroubleshootingDecision(
            ticket_id=ticket.id,
            suggestion_id=suggestion_id,
            accepted=accepted,
            technician_id=technician.id,
        )
        db.add(decision)
    else:
        decision.accepted = accepted
        decision.technician_id = technician.id

    db.commit()
    return {"suggestion_id": suggestion_id, "accepted": accepted}

