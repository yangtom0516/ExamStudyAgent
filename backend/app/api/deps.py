"""Shared FastAPI dependencies. Endpoints declare what they need, e.g. `user: CurrentUser`.

Ownership rule: an item that exists but belongs to someone else gets the same 404 as one that
doesn't exist, so other users' IDs can't be probed.
"""

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.models import Attempt, Course, Document, Exam, SessionStatus, StudySession, User
from app.db.session import get_db
from app.services.security import read_access_token
from app.services.storage import Storage
from app.ingest.embedding import Embedder
from app.services.vectors import VectorStore

AUTH_COOKIE = "access_token"

DbSession = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


async def get_current_user(request: Request, db: DbSession, settings: SettingsDep) -> User:
    token = request.cookies.get(AUTH_COOKIE)
    user_id = read_access_token(token, settings) if token else None
    user = await db.get(User, user_id) if user_id else None
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not logged in")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_owned_course(course_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Course:
    """The course from the URL's {course_id}, if it belongs to the logged-in user."""
    course = await db.scalar(select(Course).where(Course.id == course_id, Course.user_id == user.id))
    if course is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Course not found")
    return course


async def get_owned_session(session_id: uuid.UUID, user: CurrentUser, db: DbSession) -> StudySession:
    """The study session from the URL's {session_id}, if its course belongs to the logged-in user."""
    study_session = await db.scalar(
        select(StudySession)
        .join(Course, StudySession.course_id == Course.id)
        .where(StudySession.id == session_id, Course.user_id == user.id)
    )
    if study_session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")
    return study_session


async def get_owned_document(document_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Document:
    """The document from the URL's {document_id}, if its session's course belongs to the logged-in user."""
    document = await db.scalar(
        select(Document)
        .join(StudySession, Document.session_id == StudySession.id)
        .join(Course, StudySession.course_id == Course.id)
        .where(Document.id == document_id, Course.user_id == user.id)
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return document


async def get_owned_exam(exam_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Exam:
    """The exam from the URL's {exam_id}, if its session's course belongs to the logged-in user."""
    exam = await db.scalar(
        select(Exam)
        .join(StudySession, Exam.session_id == StudySession.id)
        .join(Course, StudySession.course_id == Course.id)
        .where(Exam.id == exam_id, Course.user_id == user.id)
    )
    if exam is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Exam not found")
    return exam


async def get_owned_attempt(attempt_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Attempt:
    """The attempt from the URL's {attempt_id}, if its exam's course belongs to the logged-in user."""
    attempt = await db.scalar(
        select(Attempt)
        .join(Exam, Attempt.exam_id == Exam.id)
        .join(StudySession, Exam.session_id == StudySession.id)
        .join(Course, StudySession.course_id == Course.id)
        .where(Attempt.id == attempt_id, Course.user_id == user.id)
    )
    if attempt is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attempt not found")
    return attempt


OwnedCourse = Annotated[Course, Depends(get_owned_course)]
OwnedSession = Annotated[StudySession, Depends(get_owned_session)]
OwnedDocument = Annotated[Document, Depends(get_owned_document)]
OwnedExam = Annotated[Exam, Depends(get_owned_exam)]
OwnedAttempt = Annotated[Attempt, Depends(get_owned_attempt)]


def require_setup(study_session: StudySession) -> None:
    """Files can only change before the session is started."""
    if study_session.status != SessionStatus.SETUP:
        raise HTTPException(status.HTTP_409_CONFLICT, "Session already started; its files are locked")


async def lock_session(db: AsyncSession, session_id: uuid.UUID) -> StudySession:
    """Lock the session's row until this transaction commits or rolls back (SELECT ... FOR UPDATE),
    and return its current state.

    Upload, delete, retry and start all take this lock before checking the session's status, so
    they run one at a time per session and a check can't go stale before the change is saved
    (e.g. a file being added just as the session is started). Other sessions aren't affected.
    """
    study_session = await db.scalar(
        select(StudySession)
        .where(StudySession.id == session_id)
        .with_for_update()
        # The row may already be loaded in this request; re-read it now that we hold the lock.
        .execution_options(populate_existing=True)
    )
    if study_session is None:  # deleted in the meantime
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")
    return study_session


def get_storage(request: Request) -> Storage:
    return request.app.state.storage


StorageDep = Annotated[Storage, Depends(get_storage)]


def get_vectors(request: Request) -> VectorStore:
    return request.app.state.vectors


VectorsDep = Annotated[VectorStore, Depends(get_vectors)]


def get_embedder(request: Request) -> Embedder:
    return request.app.state.embedder


EmbedderDep = Annotated[Embedder, Depends(get_embedder)]
