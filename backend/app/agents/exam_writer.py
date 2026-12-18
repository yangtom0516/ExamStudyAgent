"""ExamWriter: an LLM agent that writes a mock exam from the session's material and saves it.

The agent decides itself which tools to call and in what order (prompts/exam_writer.md says what
a good exam is, not a fixed sequence). ADK runs the loop: send the conversation to the model, run
the tool it asks for, append the result, repeat until the model answers in plain text.

`run_exam_writer` runs it once on its own (the terminal script in 4d, evals). In step 6 the agent
becomes a tool of StudyCoach instead.
"""

from dataclasses import dataclass
from pathlib import Path

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm

from app.agents.models import make_model
from app.agents.running import AgentRun, ProgressCallback, ToolStep, on_tool_error, run_agent
from app.agents.tools import AgentServices, make_exam_writer_tools
from app.agents.tools.context import LAST_EXAM_ID, Identity, initial_state
from app.config import Settings

__all__ = ["ExamWriterRun", "ToolStep", "build_exam_writer", "on_tool_error", "run_exam_writer"]

PROMPT = (Path(__file__).parent / "prompts" / "exam_writer.md").read_text(encoding="utf-8")
# Read by StudyCoach (step 6) to decide when to call ExamWriter.
DESCRIPTION = (
    "Writes a mock exam from this study session's lecture slides and notes, checks it and saves "
    "it. Give it the student's request: topics, number and types of questions."
)

CALL_LIMIT_MESSAGE = "I couldn't finish that; try a smaller request."
FAILED_MESSAGE = "Something went wrong while writing the exam; please try again."
SAVED_ANYWAY = " The exam was saved before that happened, so you can still open it."


def _instruction(_context) -> str:
    # Given as a function so ADK uses the text as-is: a plain string would have its {...} parts
    # treated as template variables, and the prompt contains JSON-like examples.
    return PROMPT


def build_exam_writer(services: AgentServices, settings: Settings, model: BaseLlm | None = None) -> LlmAgent:
    """`model` replaces the configured one (tests use a scripted fake)."""
    return LlmAgent(
        name="exam_writer",
        description=DESCRIPTION,
        model=model or make_model(settings.exam_model, settings),
        instruction=_instruction,
        tools=make_exam_writer_tools(services),
        on_tool_error_callback=on_tool_error,
    )


# --- running it once --------------------------------------------------------------------


@dataclass
class ExamWriterRun(AgentRun):
    exam_id: str | None = None  # set whenever an exam was saved, even if the run failed afterwards


async def run_exam_writer(
    services: AgentServices,
    settings: Settings,
    *,
    identity: Identity,
    request: str,
    model: BaseLlm | None = None,
    max_llm_calls: int | None = None,
    on_progress: ProgressCallback | None = None,
) -> ExamWriterRun:
    """Run ExamWriter once for `request`. Never raises: failures come back in `error`/`reply`."""
    state = initial_state(
        user_id=identity.user_id, course_id=identity.course_id, session_id=identity.session_id, request=request
    )
    base = await run_agent(
        build_exam_writer(services, settings, model),
        state=state,
        message=request,
        max_llm_calls=max_llm_calls or settings.exam_max_llm_calls,
        on_progress=on_progress,
    )
    run = ExamWriterRun(**vars(base), exam_id=base.state.get(LAST_EXAM_ID) or None)
    if run.error:
        run.reply = (CALL_LIMIT_MESSAGE if run.error == "call_limit" else FAILED_MESSAGE) + (
            SAVED_ANYWAY if run.exam_id else ""
        )
    return run
