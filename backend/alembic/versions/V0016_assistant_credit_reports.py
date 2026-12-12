"""Keep generated credit PDFs out of assistant event and model payloads."""

import sqlalchemy as sa

from alembic import op

revision = "V0016"
down_revision = "V0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_credit_reports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "turn_id",
            sa.String(64),
            sa.ForeignKey("assistant_turns.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("filename", sa.String(64), nullable=False),
        sa.Column("pdf", sa.LargeBinary(), nullable=False),
        sa.Column("model_commentary", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_assistant_credit_reports_turn_id", "assistant_credit_reports", ["turn_id"])


def downgrade() -> None:
    op.drop_table("assistant_credit_reports")
