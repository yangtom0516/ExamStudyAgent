"""Grader: an LLM agent that grades the written answers of one attempt, by each question's rubric.

Multiple choice and blank answers are graded by plain code before it runs (app/grading/answers.py);
after it, plain code checks that every question has a grade and sums the score
(services/attempts.py, complete_attempt). The agent decides which tools to call and when
(prompts/grader.md); which attempt it grades is set by the server in the session state.
"""

import logging
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm

from app.agents.models import make_model
from app.agents.running import AgentRun, ProgressCallback, on_tool_error, run_agent
from app.agents.tools import AgentServices, make_grader_tools
from app.agents.tools.context import Identity, initial_state, session_is_theirs
from app.config import Settings
from app.db.models import AttemptStatus
from app.services import attempts as attempt_service

logger = logging.getLogger(__name__)

PROMPT = (Path(__file__).parent / "prompts" / "grader.md").read_text(encoding="utf-8")
# Read by StudyCoach (step 6) to decide when to call Grader.
DESCRIPTION = (
    "Grades the written answers of the student's submitted exam attempt by each question's "
    "rubric, and records points and feedback per question."
)


def _instruction(_context) -> str:
    # A function, so ADK uses the text as-is instead of treating {...} as template variables.
    return PROMPT


def build_grader(services: AgentServices, settings: Settings, model: BaseLlm | None = None) -> LlmAgent:
    """`model` replaces the configured one (tests use a scripted fake)."""
    return LlmAgent(
        name="grader",
        description=DESCRIPTION,
        model=model or make_model(settings.grader_model, settings),
        instruction=_instruction,
        tools=make_grader_tools(services),
        on_tool_error_callback=on_tool_error,
    )


# --- running it on an attempt -------------------------------------------------------------

GRADE_MESSAGE = "Grade the written answers of this attempt."
NOT_FOUND_MESSAGE = "That attempt doesn't exist."
ALREADY_GRADED_MESSAGE = "This attempt is already graded."
INCOMPLETE_MESSAGE = (
    "I couldn't grade every answer ({missing} still without a grade). The grades so far are kept; "
    "press Regrade to finish."
)


@dataclass
class GraderRun(AgentRun):
    attempt_id: str = ""
    status: str | None = None  # the attempt's status afterwards; None if it wasn't found
    score: int | None = None
    max_score: int | None = None
    missing: list[str] = field(default_factory=list)  # questions still without a grade
    agent_ran: bool = False  # False when plain code had nothing left for the agent


async def run_grader(
    services: AgentServices,
    settings: Settings,
    *,
    identity: Identity,
    attempt_id: uuid.UUID,
    model: BaseLlm | None = None,
    max_llm_calls: int | None = None,
    on_progress: ProgressCallback | None = None,
) -> GraderRun:
    """Grade an attempt's written answers, then let plain code check and sum the score.

    The attempt is `grading` while the agent runs, then `graded` when every question has a
    grade, else `grading_failed` (grades so far are kept; running this again grades the rest).
    Never raises: failures come back in `error`/`reply`.
    """
    run = GraderRun(attempt_id=str(attempt_id))
    async with services.sessionmaker() as db:
        found = await attempt_service.load_for_grading(db, attempt_id, identity.session_id)
        if found is None or not await session_is_theirs(db, identity):
            run.error, run.reply = "not_found", NOT_FOUND_MESSAGE
            return run
        attempt, exam = found
        if attempt.status == AttemptStatus.GRADED:
            run.reply = ALREADY_GRADED_MESSAGE
        else:
            graded = await attempt_service.agent_graded_ids(db, attempt.id)
            left = [q for q in attempt_service.written_questions_to_grade(attempt, exam) if q["id"] not in graded]
            if left:
                attempt.status = AttemptStatus.GRADING
            else:
                await attempt_service.complete_attempt(db, attempt, exam)
            await db.commit()
        _copy_status(run, attempt)
    if run.status == AttemptStatus.GRADED:
        run.reply = run.reply or _graded_message(run)
        return run  # already graded, or nothing for the agent: no model call

    state = initial_state(
        user_id=identity.user_id,
        course_id=identity.course_id,
        session_id=identity.session_id,
        attempt_id=attempt_id,
    )
    base = await run_agent(
        build_grader(services, settings, model),
        state=state,
        message=GRADE_MESSAGE,
        max_llm_calls=max_llm_calls or settings.grader_max_llm_calls,
        on_progress=on_progress,
    )
    run = GraderRun(**vars(base), attempt_id=str(attempt_id), agent_ran=True)

    try:
        async with services.sessionmaker() as db:
            attempt, exam = await attempt_service.load_for_grading(db, attempt_id, identity.session_id)
            run.missing = await attempt_service.complete_attempt(db, attempt, exam)
            if run.missing:
                attempt.status = AttemptStatus.GRADING_FAILED
            await db.commit()
            _copy_status(run, attempt)
    except Exception:  # the attempt stays `grading`; running this again recovers it
        logger.exception("Could not finish grading attempt %s", attempt_id)
        run.error, run.missing = "failed", run.missing or ["(unknown)"]

    if run.missing:
        run.error = run.error or "incomplete"
        run.reply = INCOMPLETE_MESSAGE.format(missing=", ".join(run.missing))
    elif not run.reply:  # e.g. the call limit hit after the last grade was recorded
        run.reply = _graded_message(run)
    return run


def _graded_message(run: GraderRun) -> str:
    return f"Graded: {run.score} of {run.max_score} points."


def _copy_status(run: GraderRun, attempt) -> None:
    run.status, run.score, run.max_score = attempt.status, attempt.score, attempt.max_score
