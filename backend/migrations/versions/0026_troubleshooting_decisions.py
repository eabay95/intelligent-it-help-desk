"""Store technician decisions on troubleshooting suggestions."""

import sqlalchemy as sa
from alembic import op


revision = "0026_troubleshooting_decisions"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "troubleshooting_decisions",
        sa.Column("ticket_id", sa.Integer(), nullable=False),
        sa.Column("suggestion_id", sa.String(64), nullable=False),
        sa.Column("accepted", sa.Boolean(), nullable=False),
        sa.Column("technician_id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("ticket_id", "suggestion_id"),
        sa.ForeignKeyConstraint(["ticket_id"], ["tickets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["technician_id"], ["profiles.id"], ondelete="RESTRICT"),
    )
    op.execute("ALTER TABLE public.troubleshooting_decisions ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON public.troubleshooting_decisions FROM PUBLIC, anon, authenticated")


def downgrade():
    op.drop_table("troubleshooting_decisions")
