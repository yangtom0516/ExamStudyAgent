"""Agent tools: plain async functions that ADK lets the model call.

Each takes `tool_context` (filled in by ADK, never by the model) to read who is asking.
"""

from app.agents.tools.context import AgentServices
from app.agents.tools.exams import make_exam_tools
from app.agents.tools.grading import make_grading_tools
from app.agents.tools.materials import make_material_tools
from app.agents.tools.scores import make_score_tools


def make_exam_writer_tools(services: AgentServices) -> list:
    """ExamWriter's tools: get_exam_profile, get_weak_topics, search_course_materials, save_exam."""
    get_exam_profile, search = make_material_tools(services)
    return [get_exam_profile, *make_score_tools(services), search, *make_exam_tools(services)]


def make_grader_tools(services: AgentServices) -> list:
    """The Grader's tools: get_attempt, search_course_materials, record_grade."""
    get_attempt, record_grade = make_grading_tools(services)
    search = next(tool for tool in make_material_tools(services) if tool.__name__ == "search_course_materials")
    return [get_attempt, search, record_grade]
