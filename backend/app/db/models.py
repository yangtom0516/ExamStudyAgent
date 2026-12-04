"""Database tables. Every change here needs a matching Alembic migration in alembic/versions/."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class User(Base):
    __tablename__ = "users"

    # Random UUIDs instead of 1, 2, 3... so IDs in URLs don't reveal how many users exist.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Stored lowercase; 3-30 characters is enforced by the API.
    username: Mapped[str] = mapped_column(String(30), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Deleting a user deletes their courses (and, through the chain, everything below).
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SessionStatus(StrEnum):
    SETUP = "setup"  # files can be uploaded and deleted
    ACTIVE = "active"  # file list locked; chat and exams allowed


class StudySession(Base):
    """A study session ("Midterm 1 prep") inside a course. It owns its files.

    Named study_sessions, not sessions: Google ADK's session store creates its own `sessions` table.
    """

    __tablename__ = "study_sessions"
    __table_args__ = (CheckConstraint("status IN ('setup', 'active')", name="status"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(10), default=SessionStatus.SETUP, server_default="setup")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DocumentKind(StrEnum):
    LECTURE = "lecture"
    PAST_EXAM = "past_exam"
    NOTES = "notes"


class DocumentStatus(StrEnum):
    QUEUED = "queued"  # uploaded, waiting for the ingestion worker
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"  # see `error`; the user can retry


class Document(Base):
    """An uploaded PDF or PPTX. The file itself lives in object storage under `storage_key`."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("kind IN ('lecture', 'past_exam', 'notes')", name="kind"),
        CheckConstraint("status IN ('queued', 'processing', 'ready', 'failed')", name="status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("study_sessions.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(255))  # original name, for display only
    storage_key: Mapped[str] = mapped_column(String(512))  # sessions/<session_id>/<document_id>.<ext>
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default=DocumentStatus.QUEUED, server_default="queued")
    error: Mapped[str | None] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(Integer)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PageSource(StrEnum):
    TEXT = "text"  # read from the file's text layer
    OCR = "ocr"  # scanned page, read by Gemini vision (step 3)


class Page(Base):
    """Extracted text of one PDF page or one slide.

    Kept so the Qdrant index can be rebuilt (e.g. with a new embedding model) without
    re-uploading files or re-running OCR. Empty `text` means no text layer (a scan).
    """

    __tablename__ = "pages"
    __table_args__ = (
        UniqueConstraint("document_id", "page_number"),
        CheckConstraint("source IN ('text', 'ocr')", name="source"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # No separate index needed: the unique constraint's index starts with document_id.
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    page_number: Mapped[int] = mapped_column(Integer)  # 1-based, as shown in PDF viewers
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(10), default=PageSource.TEXT, server_default="text")


class Topic(Base):
    """A topic of a course ("Heaps"), merged across all its documents by normalized name.

    Topics belong to the course, not to a session, so scores (step 5) carry over between sessions.
    """

    __tablename__ = "topics"
    __table_args__ = (UniqueConstraint("course_id", "normalized_name"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))  # as first seen, for display
    normalized_name: Mapped[str] = mapped_column(String(100))  # lowercase, punctuation removed; the merge key


class DocumentTopic(Base):
    """Which pages of a document cover a topic. A topic can have several ranges in one document."""

    __tablename__ = "document_topics"

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    topic_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("topics.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    page_start: Mapped[int] = mapped_column(Integer, primary_key=True)
    page_end: Mapped[int] = mapped_column(Integer)


class QuestionType(StrEnum):
    MULTIPLE_CHOICE = "multiple_choice"
    SHORT_ANSWER = "short_answer"
    LONG_ANSWER = "long_answer"
    OTHER = "other"


class PastExamQuestion(Base):
    """One question of an uploaded past exam: structure only (type and points), no content.

    Used to give ExamWriter a realistic shape for its exams ("about 10 MC, 3 short, 1 long").
    """

    __tablename__ = "past_exam_questions"
    __table_args__ = (
        CheckConstraint(
            "type IN ('multiple_choice', 'short_answer', 'long_answer', 'other')", name="type"
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, primary_key=True)  # 1, 2, 3... order in the exam
    number: Mapped[str] = mapped_column(String(20))  # as printed: "3", "Q2", "4b"
    type: Mapped[str] = mapped_column(String(20))
    points: Mapped[int | None] = mapped_column(Integer)  # only when printed


class Exam(Base):
    """A mock exam written by ExamWriter inside a study session.

    `questions` holds the whole exam as JSON, answer key included (format: services/exams.py,
    `Question`). It's always read and written as one piece, so one JSON column is simpler than a
    questions table. The API strips `answer` and `rubric` before an attempt is graded.
    """

    __tablename__ = "exams"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("study_sessions.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    request: Mapped[str] = mapped_column(Text)  # what the student asked for, word for word
    questions: Mapped[list[dict]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AttemptStatus(StrEnum):
    SUBMITTED = "submitted"  # answers saved; written answers still waiting for the Grader
    GRADING = "grading"  # the Grader agent is running
    GRADED = "graded"  # every question has a grade; score is set
    GRADING_FAILED = "grading_failed"  # the Grader stopped early; grades so far are kept, Regrade re-runs


class Attempt(Base):
    """One submission of answers to an exam. An exam can be taken several times.

    `answers` maps question id to the student's answer: {"q1": "The backup ...", "q2": ""}.
    Every question of the exam has a key ("" = not answered); multiple-choice answers are stored
    with the choice's spelling.
    """

    __tablename__ = "attempts"
    __table_args__ = (
        CheckConstraint("status IN ('submitted', 'grading', 'graded', 'grading_failed')", name="status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    exam_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    answers: Mapped[dict[str, str]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(
        String(20), default=AttemptStatus.SUBMITTED, server_default="submitted"
    )
    score: Mapped[int | None] = mapped_column(Integer)  # set once graded
    max_score: Mapped[int] = mapped_column(Integer)  # the exam's total points
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GradedBy(StrEnum):
    CODE = "code"  # multiple choice, or a blank answer: no LLM needed
    AGENT = "agent"  # a written answer graded by the Grader agent


class AttemptGrade(Base):
    """The grade of one question in one attempt. Regrading overwrites it (upsert on the key).

    `topic_id` and `max_points` are copied from the exam, so topic scores are a plain GROUP BY
    over this table instead of a walk through each exam's JSON.
    """

    __tablename__ = "attempt_grades"
    __table_args__ = (
        CheckConstraint("points BETWEEN 0 AND max_points", name="points"),
        CheckConstraint("graded_by IN ('code', 'agent')", name="graded_by"),
    )

    attempt_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("attempts.id", ondelete="CASCADE"), primary_key=True
    )
    question_id: Mapped[str] = mapped_column(String(10), primary_key=True)  # "q3"
    topic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"), index=True)
    points: Mapped[int] = mapped_column(Integer)
    max_points: Mapped[int] = mapped_column(Integer)
    feedback: Mapped[str] = mapped_column(Text)
    citations: Mapped[list[dict]] = mapped_column(JSONB, default=list, server_default="[]")  # [{document_id, page}]
    graded_by: Mapped[str] = mapped_column(String(10))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
