"""Add ticket assignments, private conversations, and message email delivery."""

import sqlalchemy as sa
from alembic import op

revision = "0002_ticket_conversations"
down_revision = "0001_supabase_identity"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ticket_assignments",
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("public.tickets.id", ondelete="CASCADE"),
                  primary_key=True, autoincrement=False),
        sa.Column("technician_id", sa.Uuid(), sa.ForeignKey("public.profiles.id", ondelete="RESTRICT"), nullable=False),
        schema="public",
    )
    op.create_table(
        "ticket_messages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("public.tickets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sender_id", sa.Uuid(), sa.ForeignKey("public.profiles.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        schema="public",
    )
    op.create_index("ix_ticket_messages_thread", "ticket_messages", ["ticket_id", "created_at", "id"], schema="public")
    op.create_table(
        "ticket_message_emails",
        sa.Column("message_id", sa.Uuid(), sa.ForeignKey("public.ticket_messages.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("recipient_id", sa.Uuid(), sa.ForeignKey("public.profiles.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        schema="public",
    )
    op.create_index("ix_ticket_message_emails_due", "ticket_message_emails", ["sent_at", "next_attempt_at"], schema="public")

    for table in ("ticket_assignments", "ticket_messages", "ticket_message_emails"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON public.{table} FROM PUBLIC, anon, authenticated")


def downgrade():
    raise RuntimeError("Back up the ticket conversations and email queue before rolling back this migration.")
