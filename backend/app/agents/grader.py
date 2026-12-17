"""Grader: an LLM agent that grades the written answers of one attempt, by each question's rubric.

Multiple choice and blank answers are graded by plain code before it runs (app/grading/answers.py);
after it, plain code checks that every question has a grade and sums the score
(services/attempts.py, complete_attempt). The agent decides which tools to call and when
(prompts/grader.md); which attempt it grades is set by the server in the session state.
"""

from pathlib import Path

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm

from app.agents.models import make_model
from app.agents.running import on_tool_error
from app.agents.tools import AgentServices, make_grader_tools
from app.config import Settings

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
