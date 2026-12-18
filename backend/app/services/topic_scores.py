"""Topic scores of a course, read from attempt_grades (no stored totals, so a regrade can never
count twice).

Counted attempts: the first graded attempt of each exam. Later attempts don't count, because the
answer key is shown once an attempt is graded: a retake mostly tests memory. Scores are per
course, so they carry over between sessions.
"""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Attempt,
    AttemptGrade,
    AttemptStatus,
    Document,
    DocumentKind,
    DocumentStatus,
    DocumentTopic,
    Exam,
    StudySession,
    Topic,
)
from app.grading.topic_scores import WEAK_LIMIT, TopicScore, pick_weak_topics


@dataclass
class WeakTopics:
    weak: list[TopicScore] = field(default_factory=list)  # weakest first
    untested: list[str] = field(default_factory=list)  # topics with material but no graded question yet


def counted_attempts(course_id: uuid.UUID):
    """Subquery: ids of the first graded attempt of each exam in the course."""
    return (
        select(Attempt.id)
        .join(Exam, Attempt.exam_id == Exam.id)
        .join(StudySession, Exam.session_id == StudySession.id)
        .where(StudySession.course_id == course_id, Attempt.status == AttemptStatus.GRADED)
        .ext(distinct_on(Attempt.exam_id))  # DISTINCT ON: one row per exam, the first by order_by
        .order_by(Attempt.exam_id, Attempt.created_at, Attempt.id)
        .subquery()
    )


async def course_topic_scores(db: AsyncSession, course_id: uuid.UUID) -> dict[uuid.UUID, TopicScore]:
    """Scores of the course's tested topics, by topic id. Untested topics are left out."""
    counted = counted_attempts(course_id)
    rows = await db.execute(
        select(
            Topic.id,
            Topic.name,
            func.sum(AttemptGrade.points),
            func.sum(AttemptGrade.max_points),
            func.count(),
        )
        .join(AttemptGrade, AttemptGrade.topic_id == Topic.id)
        .where(AttemptGrade.attempt_id.in_(select(counted.c.id)))
        .group_by(Topic.id, Topic.name)
    )
    return {
        topic_id: TopicScore(topic_id, name, int(earned), int(possible), questions)
        for topic_id, name, earned, possible, questions in rows.all()
    }


async def weak_topics(
    db: AsyncSession, course_id: uuid.UUID, *, session_id: uuid.UUID | None = None, limit: int = WEAK_LIMIT
) -> WeakTopics:
    """The course's weakest topics, and the topics never tested yet.

    With `session_id`, only topics this session's lectures and notes cover (the only ones
    ExamWriter can write questions on); their scores still come from the whole course.
    """
    scores = await course_topic_scores(db, course_id)
    in_scope = await _topics_with_material(db, course_id, session_id)
    if session_id is not None:
        scores = {topic_id: score for topic_id, score in scores.items() if topic_id in in_scope}
    untested = sorted(name for topic_id, name in in_scope.items() if topic_id not in scores)
    return WeakTopics(weak=pick_weak_topics(list(scores.values()), limit), untested=untested)


async def _topics_with_material(
    db: AsyncSession, course_id: uuid.UUID, session_id: uuid.UUID | None
) -> dict[uuid.UUID, str]:
    """Topics covered by ready lectures or notes: in one session, or anywhere in the course."""
    query = (
        select(Topic.id, Topic.name)
        .join(DocumentTopic, DocumentTopic.topic_id == Topic.id)
        .join(Document, DocumentTopic.document_id == Document.id)
        .where(
            Topic.course_id == course_id,
            Document.status == DocumentStatus.READY,
            Document.kind.in_([DocumentKind.LECTURE, DocumentKind.NOTES]),
        )
        .distinct()
    )
    if session_id is not None:
        query = query.where(Document.session_id == session_id)
    return dict((await db.execute(query)).all())
