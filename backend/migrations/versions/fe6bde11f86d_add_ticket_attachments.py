"""add ticket attachments."""

from alembic import op
import sqlalchemy as sa


revision = 'fe6bde11f86d'
down_revision = '0004_ticket_realtime'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ticket_attachments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "ticket_id",
            sa.Integer(),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "uploaded_by",
            sa.Uuid(),
            sa.ForeignKey("profiles.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("storage_path", sa.String(300), nullable=False, unique=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_index(
        "ix_ticket_attachments_ticket",
        "ticket_attachments",
        ["ticket_id", "created_at"],
    )


def downgrade():
    op.drop_index(
        "ix_ticket_attachments_ticket",
        table_name="ticket_attachments",
    )
    op.drop_table("ticket_attachments")