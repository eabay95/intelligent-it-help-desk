"""add classification feedback."""

from alembic import op
import sqlalchemy as sa


revision = 'ce04cf216aab'
down_revision = 'd6c433a98ee5'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "classification_feedback",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("ticket_id", sa.Integer(), nullable=False),
        sa.Column("original_category", sa.String(length=40), nullable=False),
        sa.Column("corrected_category", sa.String(length=40), nullable=False),
        sa.Column("original_model_version", sa.Text(), nullable=True),
        sa.Column("original_confidence", sa.Float(), nullable=True),
        sa.Column("reviewer_id", sa.Uuid(), nullable=False),
        sa.Column(
            "reviewed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "approved",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("exported_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["ticket_id"],
            ["tickets.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"],
            ["profiles.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_classification_feedback_ticket",
        "classification_feedback",
        ["ticket_id", "reviewed_at"],
    )


def downgrade():
    op.drop_index(
        "ix_classification_feedback_ticket",
        table_name="classification_feedback",
    )
    op.drop_table("classification_feedback")