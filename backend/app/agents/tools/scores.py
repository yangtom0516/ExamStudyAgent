"""The student's results by topic, for choosing what to write questions on."""

from google.adk.tools import ToolContext

from app.agents.tools.context import AgentServices, MissingIdentityError, identity_from, session_is_theirs, tool_error
from app.grading.topic_scores import MASTERED, MIN_POINTS
from app.services.topic_scores import weak_topics


def make_score_tools(services: AgentServices) -> list:
    async def get_weak_topics(tool_context: ToolContext) -> dict:
        """The student's weakest topics in this session, from their graded mock exams, and the
        topics they haven't been tested on yet. Use it to choose topics when the student doesn't
        name any.

        Returns:
            weak: up to 5 topics, weakest first, each with name, score_percent, points_earned and
                points_possible (from the first graded attempt of each exam in this course).
            untested: topics of this session with no graded question yet.
            Both can be empty, e.g. before the student's first graded exam.
        """
        try:
            who = identity_from(tool_context)
        except MissingIdentityError as exc:
            return tool_error(str(exc))
        async with services.sessionmaker() as db:
            if not await session_is_theirs(db, who):
                return tool_error("Session not found")
            result = await weak_topics(db, who.course_id, session_id=who.session_id)
        return {
            "ok": True,
            "weak": [
                {
                    "name": s.name,
                    "score_percent": s.percent,
                    "points_earned": s.points_earned,
                    "points_possible": s.points_possible,
                }
                for s in result.weak
            ],
            "untested": result.untested,
            "rule": f"weak = below {round(MASTERED * 100)}% with at least {MIN_POINTS} points tested",
        }

    return [get_weak_topics]
