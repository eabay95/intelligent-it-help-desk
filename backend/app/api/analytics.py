from collections import Counter
from datetime import date, datetime, time, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import DB, require_technician
from app.models.conversation import TicketAssignment
from app.models.profile import Profile
from app.models.ticket import Ticket

router = APIRouter(
    prefix="/analytics",
    tags=["analytics"],
    dependencies=[Depends(require_technician)],
)


@router.get("")
def get_analytics(
    db: DB,
    date_from: date | None = None,
    date_to: date | None = None,
):
    query = select(Ticket).order_by(Ticket.created_at.desc())

    if date_from is not None:
        start = datetime.combine(date_from, time.min, tzinfo=timezone.utc)
        query = query.where(Ticket.created_at >= start)

    if date_to is not None:
        end = datetime.combine(date_to, time.max, tzinfo=timezone.utc)
        query = query.where(Ticket.created_at <= end)

    tickets = list(db.scalars(query).all())

    status_counts = Counter(ticket.status for ticket in tickets)
    category_counts = Counter(ticket.category for ticket in tickets)
    priority_counts = Counter(ticket.priority for ticket in tickets)
    volume_by_day = Counter(
        ticket.created_at.date().isoformat()
        for ticket in tickets
    )

    resolution_hours = [
        (ticket.resolved_at - ticket.created_at).total_seconds() / 3600
        for ticket in tickets
        if ticket.resolved_at is not None
    ]

    ticket_ids = [ticket.id for ticket in tickets]
    workloads = []

    if ticket_ids:
        rows = db.execute(
            select(
                Profile.full_name,
                TicketAssignment.ticket_id,
            )
            .join(Profile, Profile.id == TicketAssignment.technician_id)
            .where(TicketAssignment.ticket_id.in_(ticket_ids))
        ).all()

        workload_counts = Counter(name or "Technician" for name, _ in rows)
        workloads = [
            {"technician": name, "tickets": count}
            for name, count in workload_counts.items()
        ]

    return {
        "total": len(tickets),
        "status_counts": dict(status_counts),
        "category_counts": dict(category_counts),
        "priority_counts": dict(priority_counts),
        "volume_over_time": [
            {"date": day, "tickets": count}
            for day, count in sorted(volume_by_day.items())
        ],
        "average_resolution_hours": (
            round(sum(resolution_hours) / len(resolution_hours), 2)
            if resolution_hours
            else None
        ),
        "technician_workloads": workloads,
    }
