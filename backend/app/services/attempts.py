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

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Attempt, AttemptGrade, AttemptStatus, Exam, GradedBy, StudySession, Topic
from app.grading.answers import check_answers, grade_by_code, needs_agent
from app.ingest.topics import normalize_topic_name
from app.services.exams import Source, check_source, material_files

MAX_FEEDBACK_CHARS = 1000
MAX_CITATIONS = 5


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


async def load_for_grading(
    db: AsyncSession, attempt_id: uuid.UUID, session_id: uuid.UUID
) -> tuple[Attempt, Exam] | None:
    """The attempt and its exam, if the attempt belongs to an exam of `session_id`.
    (Callers check that the session belongs to the user.)"""
    row = (
        await db.execute(
            select(Attempt, Exam)
            .join(Exam, Attempt.exam_id == Exam.id)
            .where(Attempt.id == attempt_id, Exam.session_id == session_id)
        )
    ).first()
    return (row[0], row[1]) if row else None


def written_questions_to_grade(attempt: Attempt, exam: Exam) -> list[dict]:
    """The questions only the Grader agent can grade (written, with an answer), in exam order."""
    ids = set(needs_agent(exam.questions, attempt.answers))
    return [q for q in exam.questions if q["id"] in ids]


async def agent_graded_ids(db: AsyncSession, attempt_id: uuid.UUID) -> set[str]:
    rows = await db.scalars(
        select(AttemptGrade.question_id).where(
            AttemptGrade.attempt_id == attempt_id, AttemptGrade.graded_by == GradedBy.AGENT
        )
    )
    return set(rows)


async def record_agent_grade(
    db: AsyncSession,
    attempt: Attempt,
    exam: Exam,
    *,
    question_id: str,
    points,
    feedback: str,
    citations: list,
) -> list[str]:
    """Check one grade from the Grader and save it, replacing an earlier grade of the question.

    Returns the problems found (nothing is saved then), [] on success. Commits.
    """
    if attempt.status == AttemptStatus.GRADED:
        return ["This attempt is already graded; its grades can't change."]
    question = next((q for q in exam.questions if q["id"] == question_id), None)
    if question is None:
        return [f"{question_id} is not a question of this exam"]
    if question["type"] == "multiple_choice":
        return [f"{question_id} is multiple choice: it was graded automatically"]
    if not attempt.answers.get(question_id, ""):
        return [f"{question_id} was left blank: it was graded automatically (0 points)"]

    errors = []
    whole = _whole_number(points)
    if whole is None or not 0 <= whole <= question["points"]:
        errors.append(f"points must be a whole number from 0 to {question['points']}")
    feedback = (feedback or "").strip()
    if not feedback:
        errors.append("feedback is empty")
    elif len(feedback) > MAX_FEEDBACK_CHARS:
        errors.append(f"feedback is longer than {MAX_FEEDBACK_CHARS} characters")
    sources, citation_errors = await _check_citations(db, exam.session_id, citations)
    errors += citation_errors
    if errors:
        return errors

    topic_ids = await _topic_ids(db, exam)
    values = {
        "attempt_id": attempt.id,
        "question_id": question_id,
        "topic_id": topic_ids[normalize_topic_name(question["topic"])],
        "points": whole,
        "max_points": question["points"],
        "feedback": feedback,
        "citations": [source.model_dump(mode="json") for source in sources],
        "graded_by": GradedBy.AGENT,
    }
    statement = insert(AttemptGrade).values(**values)
    replace = {column: statement.excluded[column] for column in ("points", "feedback", "citations", "graded_by")}
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=[AttemptGrade.attempt_id, AttemptGrade.question_id],
            set_=replace | {"updated_at": func.now()},
        )
    )
    await db.commit()
    return []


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


def _whole_number(value) -> int | None:
    """Points as an int; models sometimes send 3.0 for 3. None for 2.5, "3", True and the like."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


async def _check_citations(db: AsyncSession, session_id: uuid.UUID, citations) -> tuple[list[Source], list[str]]:
    """Citations must be real pages of the session's lectures/notes, like an exam's sources."""
    if not citations:
        return [], []
    if not isinstance(citations, list):
        return [], ['citations must be a list of {"document_id": ..., "page": ...}']
    if len(citations) > MAX_CITATIONS:
        return [], [f"at most {MAX_CITATIONS} citations"]
    files = await material_files(db, session_id)
    sources, errors = [], []
    for number, citation in enumerate(citations, start=1):
        try:
            source = Source.model_validate(citation)
        except ValidationError:
            errors.append(f'citation {number}: must be {{"document_id": ..., "page": ...}}')
            continue
        if problem := check_source(source, files):
            errors.append(f"citation {number}: {problem}")
        else:
            sources.append(source)
    return sources, errors
