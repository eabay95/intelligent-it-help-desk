import csv
import io
from uuid import UUID
from fastapi import HTTPException
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select

from app.api.auth import DB, require_technician
from app.models.conversation import ClassificationFeedback
from app.models.ticket import Ticket, utc_now


class ReviewPayload(BaseModel):
    correct: bool

router = APIRouter(
    prefix="/feedback",
    tags=["classification feedback"],
    dependencies=[Depends(require_technician)],
)


@router.get("")
def list_feedback(
    db: DB,
    limit: int = Query(default=100, ge=1, le=500),
):
    rows = db.scalars(
        select(ClassificationFeedback)
        .order_by(ClassificationFeedback.reviewed_at.desc())
        .limit(limit)
    ).all()

    return [
        {
            "id": str(row.id),
            "ticket_id": row.ticket_id,
            "original_category": row.original_category,
            "corrected_category": row.corrected_category,
            "original_model_version": row.original_model_version,
            "original_confidence": row.original_confidence,
            "reviewer_id": str(row.reviewer_id),
            "reviewed_at": row.reviewed_at,
            "approved": row.approved,
            "prediction_correct": row.prediction_correct,
            "exported_at": row.exported_at,
        }
        for row in rows
    ]


@router.get("/summary")
def feedback_summary(db: DB):
    rows = db.scalars(select(ClassificationFeedback)).all()
    corrections = [row for row in rows if not row.prediction_correct]

    return {
        "reviewed_count": len(rows),
        "correct_predictions": sum(row.prediction_correct for row in rows),
        "accuracy": (
            round(
                sum(row.prediction_correct for row in rows) / len(rows),
                4,
            )
            if rows
            else None
        ),
        "total_corrections": len(corrections),
        "approved_corrections": sum(row.approved for row in corrections),
        "pending_corrections": sum(not row.approved for row in corrections),
        "corrections_by_original_category": _count_by(
            corrections, "original_category"
        ),
        "corrections_by_corrected_category": _count_by(
            corrections, "corrected_category"
        ),
    }


@router.get("/export")
def export_feedback(db: DB):
    rows = db.scalars(
        select(ClassificationFeedback)
        .where(ClassificationFeedback.approved.is_(True))
        .order_by(ClassificationFeedback.reviewed_at)
    ).all()

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow([
        "ticket_id",
        "original_category",
        "corrected_category",
        "original_model_version",
        "original_confidence",
        "reviewer_id",
        "reviewed_at",
        "prediction_correct",
    ])

    for row in rows:
        writer.writerow([
            row.ticket_id,
            row.original_category,
            row.corrected_category,
            row.original_model_version,
            row.original_confidence,
            row.reviewer_id,
            row.reviewed_at.isoformat(),
            row.prediction_correct,
        ])

    for row in rows:
        row.exported_at = utc_now()
    db.commit()

    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={
            "Content-Disposition": (
                "attachment; filename=classification-feedback.csv"
            )
        },
    )


@router.post("/tickets/{ticket_id}/review")
def review_prediction(
    ticket_id: int,
    payload: ReviewPayload,
    db: DB,
    technician=Depends(require_technician),
):
    ticket = db.get(Ticket, ticket_id)

    if ticket is None:
        raise HTTPException(404, "Ticket not found.")
    if ticket.classification_source != "model":
        raise HTTPException(409, "Only model-classified tickets can be reviewed.")
    if not payload.correct:
        raise HTTPException(
            422,
            "Use the ticket category correction endpoint for an incorrect prediction.",
        )

    feedback = ClassificationFeedback(
        ticket_id=ticket.id,
        original_category=ticket.category,
        corrected_category=ticket.category,
        original_model_version=ticket.classification_model_version,
        original_confidence=ticket.classification_confidence,
        reviewer_id=technician.id,
        prediction_correct=True,
    )
    db.add(feedback)
    db.commit()
    db.refresh(feedback)

    return {
        "id": str(feedback.id),
        "ticket_id": feedback.ticket_id,
        "prediction_correct": feedback.prediction_correct,
    }


def _count_by(rows, field):
    counts = {}

    for row in rows:
        value = getattr(row, field)
        counts[value] = counts.get(value, 0) + 1

    return counts

@router.patch("/{feedback_id}/approve")
def approve_feedback(feedback_id: UUID, db: DB):
    feedback = db.get(ClassificationFeedback, feedback_id)

    if feedback is None:
        raise HTTPException(404, "Feedback not found.")

    feedback.approved = True
    db.commit()
    db.refresh(feedback)

    return {
        "id": str(feedback.id),
        "approved": feedback.approved,
    }
