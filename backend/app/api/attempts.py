"""Taking an exam: submitting answers and reading the results.

Submitting grades multiple choice and blank answers at once (plain code, app/grading/answers.py).
Written answers wait for the Grader agent (step 5d; in step 6 the chat triggers it).

The answer key stays hidden until the attempt is graded: before that, GET /attempts/{id} shows
only the student's own answers, not even the multiple-choice results (their feedback names the
correct choice, and the same exam can be taken again).
"""

import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DbSession, OwnedAttempt, OwnedExam
from app.db.models import Attempt, AttemptStatus, Exam
from app.services.attempts import create_attempt, load_grades
from app.services.exams import MAX_QUESTIONS, PublicQuestion, Source

router = APIRouter(tags=["attempts"])


class AnswersIn(BaseModel):
    # {"q1": "The backup confirms the current view", "q2": "..."}; missing questions count as blank.
    answers: dict[str, str] = Field(max_length=MAX_QUESTIONS)


class AttemptCreated(BaseModel):
    attempt_id: uuid.UUID
    status: str  # "graded" if plain code could grade everything, else "submitted"


class AttemptSummary(BaseModel):
    id: uuid.UUID
    status: str
    score: int | None
    max_score: int
    created_at: datetime
    graded_at: datetime | None


class QuestionResult(BaseModel):
    """A question's grade and its answer key: only once the attempt is graded."""

    points_earned: int
    correct: bool  # full points
    feedback: str
    citations: list[Source]  # pages the Grader pointed to
    answer: str  # the correct choice, or the model answer
    rubric: list[str]
    sources: list[Source]  # pages the question was written from


class AttemptQuestion(PublicQuestion):
    your_answer: str
    result: QuestionResult | None  # None until graded


class AttemptOut(AttemptSummary):
    exam_id: uuid.UUID
    exam_title: str
    questions: list[AttemptQuestion]


@router.post("/exams/{exam_id}/attempts", response_model=AttemptCreated, status_code=status.HTTP_201_CREATED)
async def submit_attempt(body: AnswersIn, exam: OwnedExam, db: DbSession):
    """Save the student's answers. 422 lists every problem (unknown question, not one of the choices, too long)."""
    result = await create_attempt(db, exam, body.answers)
    if result.errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, result.errors)
    return AttemptCreated(attempt_id=result.attempt_id, status=result.status)


@router.get("/exams/{exam_id}/attempts", response_model=list[AttemptSummary])
async def list_attempts(exam: OwnedExam, db: DbSession):
    """The exam's attempts, newest first."""
    attempts = await db.scalars(
        select(Attempt).where(Attempt.exam_id == exam.id).order_by(Attempt.created_at.desc(), Attempt.id)
    )
    return [AttemptSummary.model_validate(attempt, from_attributes=True) for attempt in attempts]


@router.get("/attempts/{attempt_id}", response_model=AttemptOut)
async def get_attempt(attempt: OwnedAttempt, db: DbSession):
    """The student's answers; once graded, also the score, feedback and answer key per question."""
    exam = await db.get(Exam, attempt.exam_id)
    graded = attempt.status == AttemptStatus.GRADED
    grades = await load_grades(db, attempt.id) if graded else {}

    questions = []
    for question in exam.questions:
        grade = grades.get(question["id"])
        result = None
        if grade is not None:
            result = QuestionResult(
                points_earned=grade.points,
                correct=grade.points == grade.max_points,
                feedback=grade.feedback,
                citations=grade.citations,
                answer=question["answer"],
                rubric=question["rubric"],
                sources=question["sources"],
            )
        questions.append(
            AttemptQuestion(
                **PublicQuestion.model_validate(question).model_dump(),
                your_answer=attempt.answers.get(question["id"], ""),
                result=result,
            )
        )
    return AttemptOut(
        **AttemptSummary.model_validate(attempt, from_attributes=True).model_dump(),
        exam_id=exam.id,
        exam_title=exam.title,
        questions=questions,
    )
