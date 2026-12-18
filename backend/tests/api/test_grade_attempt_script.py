"""scripts/grade_attempt.py against the test database, with a scripted model instead of Gemini
(no API cost): listing exams, a whole run's output, and refusals."""

import asyncio
import io

import pytest

from app.config import get_settings
from scripts.grade_attempt import ScriptError, demo_answers, format_exams, grade, list_exams
from tests.helpers import FakeTopics, ScriptedModel, call, create_course, create_session, make_pdf, open_agent_services, say, upload_ok


@pytest.fixture
def exam(client, login_as, run_ingest, save_exam) -> dict:
    """Alice's exam: q1 multiple choice (2 points), q2 short answer (4 points)."""
    login_as("alice")
    session = create_session(client, create_course(client, "EECS 491")["id"], name="Midterm prep")
    lecture = upload_ok(client, session["id"], filename="Lecture 5.pdf", content=make_pdf(["a", "b"]))
    run_ingest(lecture["id"], topics=FakeTopics([("View Service", 1, 2)]))
    assert client.post(f"/sessions/{session['id']}/start").status_code == 200
    source = [{"document_id": lecture["id"], "page": 2}]
    questions = [
        {"type": "multiple_choice", "topic": "View Service", "points": 2, "prompt": "Who picks the primary?",
         "choices": ["The client", "The view service"], "answer": "The view service", "sources": source},
        {"type": "short_answer", "topic": "View Service", "points": 4, "prompt": "Why wait for the backup?",
         "answer": "So no update is lost.", "rubric": ["No lost updates"], "sources": source},
    ]
    result = save_exam(session["id"], {"title": "Quiz", "questions": questions})
    return {"id": str(result.exam_id), "questions": questions, "lecture": lecture["id"]}


def run_script(**kwargs) -> tuple[str, object]:
    out = io.StringIO()

    async def _go():
        async with open_agent_services() as services:
            return await grade(services, get_settings(), max_llm_calls=10, out=out, **kwargs)

    run = asyncio.run(_go())
    return out.getvalue(), run


def test_listing_shows_exams_with_their_attempts(exam, client):
    async def _go():
        async with open_agent_services() as services, services.sessionmaker() as db:
            return await list_exams(db)

    client.post(f"/exams/{exam['id']}/attempts", json={"answers": {"q1": "The client"}})
    text = "\n".join(format_exams(asyncio.run(_go())))
    assert f"{exam['id']}  Quiz" in text
    assert "alice / EECS 491 / Midterm prep" in text
    assert "1 multiple choice, 1 short answer, 6 points; 1 attempt (1 graded)" in text


def test_a_whole_run_prints_progress_results_and_topic_changes(exam):
    model = ScriptedModel(
        script=[
            [call("get_attempt")],
            [call("record_grade", question_id="q2", points=1, feedback="Too vague.",
                  citations=[{"document_id": exam["lecture"], "page": 2}])],
            [say("I graded 1 answer.")],
        ]
    )
    stored = [{**q, "id": f"q{i}"} for i, q in enumerate(exam["questions"], start=1)]
    output, run = run_script(exam_id=exam["id"], answers=demo_answers(stored, "bad"), answers_label="demo 'bad'", model=model)

    assert (run.status, run.score) == ("graded", 1)
    lines = output.splitlines()
    assert lines[:3] == [
        "Course 'EECS 491', session 'Midterm prep'",
        "Exam 'Quiz': 1 multiple choice, 1 short answer, 6 points",
        "Answers: demo 'bad'",
    ]
    assert "[1] get_attempt()" in lines
    assert "[1] -> 1 written answer to grade" in lines
    assert "[2] -> saved q2: 1 point; none left" in lines
    assert "Status: graded, score 1 / 6" in lines
    assert "q1  multiple choice, View Service: 0/2 (by code)" in lines
    assert "q2  short answer, View Service: 1/4 (by agent)" in lines
    assert "    Cites: Lecture 5.pdf p.2" in lines
    assert "    Rubric: No lost updates" in lines
    assert lines[-1].split() == ["View", "Service", "untested", "->", "17%", "(1/6)"]


def test_only_multiple_choice_answered_costs_nothing(exam):
    model = ScriptedModel(script=[[say("unused")]])
    output, run = run_script(exam_id=exam["id"], answers={"q1": "The view service"}, answers_label="mine", model=model)
    assert model.requests == []
    assert "graded by plain code (no cost)" in output and "Status: graded, score 2 / 6" in output


def test_refusals(exam, client):
    model = ScriptedModel(script=[[say("unused")]])
    with pytest.raises(ScriptError, match="isn't an exam id"):
        run_script(exam_id="nope", answers={}, model=model)
    with pytest.raises(ScriptError, match="The answers were refused"):
        run_script(exam_id=exam["id"], answers={"q1": "Maybe"}, model=model)
    graded = client.post(f"/exams/{exam['id']}/attempts", json={"answers": {"q1": "The client"}}).json()
    with pytest.raises(ScriptError, match="already graded"):
        run_script(attempt_id=graded["attempt_id"], model=model)
    assert model.requests == []
