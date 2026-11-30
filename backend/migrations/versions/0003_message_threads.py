"""Add private notes and retry IDs to existing messages."""

import sqlalchemy as sa
from alembic import op

revision = "0003_message_threads"
down_revision = "0002_ticket_conversations"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("ticket_messages", sa.Column("is_internal", sa.Boolean(), nullable=False,
                                               server_default=sa.false()), schema="public")
    op.add_column("ticket_messages", sa.Column("request_id", sa.Uuid()), schema="public")
    op.create_unique_constraint("uq_ticket_message_request", "ticket_messages",
                                ["ticket_id", "sender_id", "request_id"], schema="public")


def downgrade():
    raise RuntimeError("Restore a reviewed backup for rollback to preserve internal-note visibility.")
