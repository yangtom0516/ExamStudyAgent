"""Attempts: saving a student's answers, grading what plain code can, and finishing the score.

Flow of one attempt:
1. create_attempt: check the answers, save them, grade multiple choice and blank answers at once.
   If nothing is left for the Grader agent, the attempt is graded right away.
2. (step 5d) the Grader agent grades the remaining written answers, one upsert per question.
3. complete_attempt: once every question has a grade, plain code sums the score.

Callers check ownership before calling (the API through OwnedExam / OwnedAttempt).
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Attempt, AttemptGrade, AttemptStatus, Exam, GradedBy, StudySession, Topic
from app.grading.answers import check_answers, grade_by_code
from app.ingest.topics import normalize_topic_name


@dataclass
class CreateResult:
    attempt_id: uuid.UUID | None = None
    status: str | None = None
    errors: list[str] = field(default_factory=list)


async def create_attempt(db: AsyncSession, exam: Exam, answers: dict[str, str]) -> CreateResult:
    """Save an attempt at `exam`, or return the problems with `answers` (nothing is saved then)."""
    cleaned, errors = check_answers(exam.questions, answers)
    if errors:
        return CreateResult(errors=errors)

    topic_ids = await _topic_ids(db, exam)
    attempt = Attempt(
        id=uuid.uuid4(),
        exam_id=exam.id,
        answers=cleaned,
        status=AttemptStatus.SUBMITTED,
        max_score=sum(q["points"] for q in exam.questions),
    )
    db.add(attempt)
    await db.flush()  # the attempt row must exist before its grades reference it

    questions = {q["id"]: q for q in exam.questions}
    for grade in grade_by_code(exam.questions, cleaned):
        db.add(
            AttemptGrade(
                attempt_id=attempt.id,
                question_id=grade.question_id,
                topic_id=topic_ids[normalize_topic_name(questions[grade.question_id]["topic"])],
                points=grade.points,
                max_points=grade.max_points,
                feedback=grade.feedback,
                citations=[],
                graded_by=GradedBy.CODE,
            )
        )
    await db.flush()
    await complete_attempt(db, attempt, exam)
    await db.commit()
    return CreateResult(attempt_id=attempt.id, status=attempt.status)


async def complete_attempt(db: AsyncSession, attempt: Attempt, exam: Exam) -> list[str]:
    """If every question of the exam has a grade, set the score and mark the attempt graded.

    Returns the ids of questions still without a grade ([] when graded). Doesn't commit.
    """
    graded = set(await db.scalars(select(AttemptGrade.question_id).where(AttemptGrade.attempt_id == attempt.id)))
    missing = [q["id"] for q in exam.questions if q["id"] not in graded]
    if not missing:
        attempt.score = await db.scalar(
            select(func.coalesce(func.sum(AttemptGrade.points), 0)).where(AttemptGrade.attempt_id == attempt.id)
        )
        attempt.status = AttemptStatus.GRADED
        attempt.graded_at = datetime.now(UTC)
    return missing


async def load_grades(db: AsyncSession, attempt_id: uuid.UUID) -> dict[str, AttemptGrade]:
    """The attempt's grades by question id."""
    grades = await db.scalars(select(AttemptGrade).where(AttemptGrade.attempt_id == attempt_id))
    return {grade.question_id: grade for grade in grades}


async def _topic_ids(db: AsyncSession, exam: Exam) -> dict[str, uuid.UUID]:
    """The course's topic ids by normalized name.

    Every exam topic is one of these: save_exam only accepts course topics, and topics are only
    deleted together with their course (which deletes the exam too).
    """
    rows = await db.execute(
        select(Topic.normalized_name, Topic.id)
        .join(StudySession, StudySession.course_id == Topic.course_id)
        .where(StudySession.id == exam.session_id)
    )
    return dict(rows.all())
