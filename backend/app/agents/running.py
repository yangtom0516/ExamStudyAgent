"""Running one agent once, shared by ExamWriter and Grader.

ADK runs the loop: send the conversation to the model, run the tools it asks for, append the
results, repeat until the model answers in plain text. This module wraps that with what every
run needs: the identity in the session state, a cap on model calls, a safety net for crashing
tools, and a record of tool calls and token usage for progress and cost reporting.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from google.adk.agents import LlmAgent, RunConfig
from google.adk.agents.invocation_context import LlmCallsLimitExceededError
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

logger = logging.getLogger(__name__)

APP_NAME = "exam_study_agent"

TECHNICAL_ERROR = (
    "{tool} failed for a technical reason (not your mistake). Try once more; if it fails again, "
    "stop and tell the student to try again later."
)


async def on_tool_error(tool, args: dict[str, Any], tool_context, error: Exception) -> dict:
    """Safety net: a tool that crashes (database or Qdrant down, Gemini embedding failing) gives the
    model an error it can react to, instead of aborting the whole run. Logged in full for us."""
    logger.error("Tool %s failed with args %s", tool.name, args, exc_info=error)
    return {"ok": False, "error": TECHNICAL_ERROR.format(tool=tool.name)}


@dataclass
class ToolStep:
    """One tool call: what the model asked for and, once it ran, what it got back."""

    name: str
    args: dict[str, Any]
    result: dict[str, Any] | None = None


@dataclass
class AgentRun:
    reply: str = ""  # the agent's final text (callers replace it with a friendly message on failure)
    error: str | None = None  # None, "call_limit" or "failed"
    steps: list[ToolStep] = field(default_factory=list)
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0  # includes the model's thinking tokens (billed as output)
    state: dict[str, Any] = field(default_factory=dict)  # the session state at the end (tools may write to it)


ProgressCallback = Callable[[ToolStep], None]


async def run_agent(
    agent: LlmAgent,
    *,
    state: dict[str, Any],
    message: str,
    max_llm_calls: int,
    on_progress: ProgressCallback | None = None,
) -> AgentRun:
    """Run `agent` once on `message`, with `state` (identity etc.) in a fresh in-memory session.
    Never raises: failures come back in `error`.

    `on_progress` is called when the model asks for a tool (result still None) and again when the
    tool's result is in, so a caller can show progress live.
    """
    session_service = InMemorySessionService()  # chat history is kept in Postgres from step 6
    user_id = str(state.get("user_id", "user"))
    session = await session_service.create_session(app_name=APP_NAME, user_id=user_id, state=state)
    runner = Runner(app_name=APP_NAME, agent=agent, session_service=session_service)
    config = RunConfig(max_llm_calls=max_llm_calls)
    content = types.Content(role="user", parts=[types.Part(text=message)])

    run = AgentRun()
    pending: dict[str, ToolStep] = {}
    try:
        async for event in runner.run_async(
            user_id=user_id, session_id=session.id, new_message=content, run_config=config
        ):
            _record(event, run, pending, on_progress)
    except LlmCallsLimitExceededError:
        logger.warning("%s hit the limit of %d model calls", agent.name, max_llm_calls)
        run.error = "call_limit"
    except Exception:
        logger.exception("%s run failed", agent.name)
        run.error = "failed"
    finally:
        await runner.close()

    finished = await session_service.get_session(app_name=APP_NAME, user_id=user_id, session_id=session.id)
    run.state = dict(finished.state) if finished else {}
    return run


def _record(event, run: AgentRun, pending: dict[str, ToolStep], on_progress: ProgressCallback | None) -> None:
    """Collect tool calls, results, the final text and token usage from one ADK event."""
    if event.usage_metadata and not event.partial:  # one complete model response = one model call
        usage = event.usage_metadata
        run.llm_calls += 1
        run.input_tokens += usage.prompt_token_count or 0
        run.output_tokens += (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)

    if not event.content or not event.content.parts:
        return
    texts = []
    for part in event.content.parts:
        if part.function_call:
            step = ToolStep(name=part.function_call.name, args=dict(part.function_call.args or {}))
            run.steps.append(step)
            pending[part.function_call.id or step.name] = step
            if on_progress:
                on_progress(step)
        elif part.function_response:
            key = part.function_response.id or part.function_response.name
            step = pending.pop(key, None)
            if step is not None:
                step.result = dict(part.function_response.response or {})
                if on_progress:
                    on_progress(step)
        elif part.text and not part.thought:
            texts.append(part.text)
    if texts and event.is_final_response():
        run.reply = "".join(texts).strip()
