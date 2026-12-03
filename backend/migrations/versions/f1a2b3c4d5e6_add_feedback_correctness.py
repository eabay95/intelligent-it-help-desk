"""Track whether reviewed model predictions were correct."""

from alembic import op
import sqlalchemy as sa


revision = "f1a2b3c4d5e6"
down_revision = "ce04cf216aab"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "classification_feedback",
        sa.Column(
            "prediction_correct",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )


def downgrade():
    op.drop_column("classification_feedback", "prediction_correct")
