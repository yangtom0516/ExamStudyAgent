"""attempts and attempt_grades

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("exam_id", sa.Uuid(), nullable=False),
        sa.Column("answers", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="submitted", nullable=False),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("max_score", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("graded_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('submitted', 'grading', 'graded', 'grading_failed')", name="ck_attempts_status"
        ),
        sa.ForeignKeyConstraint(["exam_id"], ["exams.id"], name="fk_attempts_exam_id_exams", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_attempts"),
    )
    op.create_index("ix_attempts_exam_id", "attempts", ["exam_id"])

    op.create_table(
        "attempt_grades",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("question_id", sa.String(length=10), nullable=False),
        sa.Column("topic_id", sa.Uuid(), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("max_points", sa.Integer(), nullable=False),
        sa.Column("feedback", sa.Text(), nullable=False),
        sa.Column("citations", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("graded_by", sa.String(length=10), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("points BETWEEN 0 AND max_points", name="ck_attempt_grades_points"),
        sa.CheckConstraint("graded_by IN ('code', 'agent')", name="ck_attempt_grades_graded_by"),
        sa.ForeignKeyConstraint(
            ["attempt_id"], ["attempts.id"], name="fk_attempt_grades_attempt_id_attempts", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["topic_id"], ["topics.id"], name="fk_attempt_grades_topic_id_topics", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("attempt_id", "question_id", name="pk_attempt_grades"),
    )
    op.create_index("ix_attempt_grades_topic_id", "attempt_grades", ["topic_id"])


def downgrade() -> None:
    op.drop_index("ix_attempt_grades_topic_id", table_name="attempt_grades")
    op.drop_table("attempt_grades")
    op.drop_index("ix_attempts_exam_id", table_name="attempts")
    op.drop_table("attempts")
