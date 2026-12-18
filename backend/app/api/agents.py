"""Running the agents from the UI, until StudyCoach's chat (step 6) takes this over.

- POST /sessions/{id}/exams: ExamWriter writes and saves an exam for the student's request.
- POST /attempts/{id}/grade: the Grader grades a submitted attempt's written answers (also Regrade).

Both wait for the agent to finish (an exam takes 1-3 minutes) and allow one agent run at a time
per session: a Redis lock `chatlock:{session_id}` with a 5-minute expiry, so a crashed server
can't leave a session locked for good. A second request meanwhile gets 409.
"""

import uuid
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, StringConstraints
from redis.asyncio import Redis

from app.agents.exam_writer import run_exam_writer
from app.agents.grader import run_grader
from app.agents.tools import AgentServices
from app.agents.tools.context import Identity
from app.api.deps import CurrentUser, DbSession, OwnedAttempt, OwnedSession, SettingsDep
from app.db.models import Exam, SessionStatus, StudySession

router = APIRouter(tags=["agents"])

LOCK_SECONDS = 300
BUSY = "An exam is being written or graded in this session; try again when it's done."

# Delete the lock only if it's still ours (it may have expired and been taken by another run).
_RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"


@asynccontextmanager
async def agent_lock(redis: Redis, session_id: uuid.UUID):
    key, token = f"chatlock:{session_id}", uuid.uuid4().hex
    if not await redis.set(key, token, nx=True, ex=LOCK_SECONDS):
        raise HTTPException(status.HTTP_409_CONFLICT, BUSY)
    try:
        yield
    finally:
        await redis.eval(_RELEASE, 1, key, token)


def agent_services(request: Request) -> AgentServices:
    state = request.app.state
    return AgentServices(sessionmaker=state.db_sessionmaker, vectors=state.vectors, embedder=state.embedder)


def agent_model(request: Request):
    """None = the configured model. Tests put a scripted fake in app.state.agent_model."""
    return getattr(request.app.state, "agent_model", None)


class ExamRequest(BaseModel):
    request: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class ExamWritten(BaseModel):
    exam_id: uuid.UUID | None  # None if no exam was saved
    reply: str  # the agent's summary, or why it couldn't write one
    error: str | None


@router.post("/sessions/{session_id}/exams", response_model=ExamWritten)
async def write_exam(
    body: ExamRequest,
    study_session: OwnedSession,
    user: CurrentUser,
    db: DbSession,
    request: Request,
    settings: SettingsDep,
):
    """Write a mock exam, e.g. {"request": "5 questions on Paxos, mostly multiple choice"}. Takes 1-3 minutes."""
    if study_session.status != SessionStatus.ACTIVE:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start the session before writing exams")
    identity = Identity(user_id=user.id, course_id=study_session.course_id, session_id=study_session.id)
    await db.rollback()  # end this request's read transaction; the agent's tools use their own
    async with agent_lock(request.app.state.redis, identity.session_id):  # rows expired by the rollback
        run = await run_exam_writer(
            agent_services(request), settings, identity=identity, request=body.request, model=agent_model(request)
        )
    return ExamWritten(exam_id=run.exam_id, reply=run.reply, error=run.error)


class GradingDone(BaseModel):
    status: str | None
    score: int | None
    max_score: int | None
    reply: str
    error: str | None


@router.post("/attempts/{attempt_id}/grade", response_model=GradingDone)
async def grade_attempt(
    attempt: OwnedAttempt, user: CurrentUser, db: DbSession, request: Request, settings: SettingsDep
):
    """Grade the attempt's written answers (multiple choice was graded on submit). Also Regrade:
    grades already recorded are kept. A graded attempt is returned as it is."""
    exam = await db.get(Exam, attempt.exam_id)
    study_session = await db.get(StudySession, exam.session_id)
    identity = Identity(user_id=user.id, course_id=study_session.course_id, session_id=study_session.id)
    attempt_id = attempt.id
    await db.rollback()  # end this request's read transaction; the agent's tools use their own
    async with agent_lock(request.app.state.redis, identity.session_id):  # rows expired by the rollback
        run = await run_grader(
            agent_services(request), settings, identity=identity, attempt_id=attempt_id, model=agent_model(request)
        )
    return GradingDone(status=run.status, score=run.score, max_score=run.max_score, reply=run.reply, error=run.error)
