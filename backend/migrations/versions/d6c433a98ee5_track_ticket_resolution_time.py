"""track ticket resolution time."""

from alembic import op
import sqlalchemy as sa


revision = 'd6c433a98ee5'
down_revision = 'fe6bde11f86d'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "tickets",
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    op.drop_column("tickets", "resolved_at")