"""Grading an attempt end to end through ADK, with a scripted model instead of Gemini (no API
cost). Everything else is real: ADK's loop, the tools, the checks, the score math and the test
database. Whether a *real* model grades *well* is checked with scripts/grade_attempt.py and evals."""

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from app.agents.grader import ALREADY_GRADED_MESSAGE, NOT_FOUND_MESSAGE, run_grader
from app.agents.tools import make_exam_writer_tools
from app.agents.tools.context import Identity, initial_state
from app.config import get_settings
from tests.helpers import (
    FakeTopics,
    ScriptedModel,
    call,
    create_course,
    create_session,
    make_pdf,
    open_agent_services,
    say,
    upload_ok,
)


def written(document_id, topic, points, prompt) -> dict:
    return {
        "type": "short_answer",
        "topic": topic,
        "points": points,
        "prompt": prompt,
        "answer": "Because the old primary may still be serving clients.",
        "rubric": ["Old primary may still be alive", "Two primaries would diverge"],
        "sources": [{"document_id": document_id, "page": 2}],
    }


@pytest.fixture
def alice(client, login_as, run_ingest, save_exam) -> dict:
    """Alice's exam: q1 multiple choice (2 points, Split Brain), q2 and q3 short answer (4 points each, View Service)."""
    login_as("alice")
    session = create_session(client, create_course(client, "EECS 491")["id"])
    lecture = upload_ok(client, session["id"], filename="Lecture 5.pdf", content=make_pdf(["a", "b", "c"]))
    run_ingest(lecture["id"], topics=FakeTopics([("Split Brain", 1, 1), ("View Service", 2, 3)]))
    assert client.post(f"/sessions/{session['id']}/start").status_code == 200
    mc = {
        "type": "multiple_choice",
        "topic": "Split Brain",
        "points": 2,
        "prompt": "What prevents split brain?",
        "choices": ["Client retries", "View check"],
        "answer": "View check",
        "sources": [{"document_id": lecture["id"], "page": 1}],
    }
    exam = save_exam(
        session["id"],
        {
            "title": "Midterm",
            "questions": [
                mc,
                written(lecture["id"], "View Service", 4, "Why wait for the backup?"),
                written(lecture["id"], "View Service", 4, "Why can't the backup take over at once?"),
            ],
        },
    )
    identity = Identity(
        user_id=uuid.UUID(client.get("/auth/me").json()["id"]),
        course_id=uuid.UUID(session["course_id"]),
        session_id=uuid.UUID(session["id"]),
    )
    return {"session": session, "exam": str(exam.exam_id), "lecture": lecture["id"], "identity": identity}


def submit(client, exam_id, answers) -> str:
    response = client.post(f"/exams/{exam_id}/attempts", json={"answers": answers})
    assert response.status_code == 201, response.text
    return response.json()["attempt_id"]


@pytest.fixture
def grade(client):
    """grade(identity, attempt_id, script, max_llm_calls=None) -> (GraderRun, the ScriptedModel)."""

    def _grade(identity, attempt_id, script, max_llm_calls=None):
        model = ScriptedModel(script=script)

        async def _go():
            async with open_agent_services() as services:
                return await run_grader(
                    services,
                    get_settings(),
                    identity=identity,
                    attempt_id=uuid.UUID(attempt_id),
                    model=model,
                    max_llm_calls=max_llm_calls,
                )

        return asyncio.run(_go()), model

    return _grade


ANSWERS = {"q1": "View check", "q2": "The old primary might still be alive.", "q3": "It just can't."}
GRADE_BOTH = [
    [call("get_attempt")],
    [
        call("record_grade", question_id="q2", points=4, feedback="Right: the old primary may be alive."),
        call("record_grade", question_id="q3", points=1, feedback="You didn't say why.", citations=[]),
    ],
    [say("I graded 2 answers.")],
]


def test_grading_records_every_answer_and_plain_code_sums_the_score(alice, client, grade):
    attempt_id = submit(client, alice["exam"], ANSWERS)

    run, model = grade(alice["identity"], attempt_id, GRADE_BOTH)

    assert run.error is None and run.agent_ran
    assert (run.status, run.score, run.max_score, run.missing) == ("graded", 7, 10, [])
    assert run.reply == "I graded 2 answers."
    assert [step.name for step in run.steps] == ["get_attempt", "record_grade", "record_grade"]
    assert model.tool_results_seen(2)[0]["questions"][1]["student_answer"] == "It just can't."

    body = client.get(f"/attempts/{attempt_id}").json()  # the results page now shows everything
    assert (body["status"], body["score"]) == ("graded", 7)
    assert [q["result"]["points_earned"] for q in body["questions"]] == [2, 4, 1]
    assert body["questions"][2]["result"]["feedback"] == "You didn't say why."
    assert body["questions"][2]["result"]["rubric"] == ["Old primary may still be alive", "Two primaries would diverge"]

    topics = {t["name"]: t["score"] for t in client.get(f"/courses/{alice['session']['course_id']}/topics").json()}
    assert topics == {"Split Brain": 100, "View Service": 62}  # 5 of 8


def test_an_unfinished_run_keeps_its_grades_and_regrade_finishes_the_rest(alice, client, grade):
    attempt_id = submit(client, alice["exam"], ANSWERS)
    stops_early = [
        [call("get_attempt")],
        [call("record_grade", question_id="q2", points=4, feedback="Good.")],
        [say("Done.")],  # forgot q3
    ]

    run, _ = grade(alice["identity"], attempt_id, stops_early)

    assert (run.status, run.error, run.missing, run.score) == ("grading_failed", "incomplete", ["q3"], None)
    assert "q3 still without a grade" in run.reply and "Regrade" in run.reply
    assert client.get(f"/attempts/{attempt_id}").json()["questions"][1]["result"] is None  # key still hidden

    finish = [[call("get_attempt")], [call("record_grade", question_id="q3", points=2, feedback="Half.")], [say("ok")]]
    rerun, model = grade(alice["identity"], attempt_id, finish)

    assert (rerun.status, rerun.score) == ("graded", 8)  # 2 + 4 kept from the first run + 2
    to_grade = model.tool_results_seen(2)[0]
    assert [q["question_id"] for q in to_grade["questions"]] == ["q3"] and to_grade["already_graded"] == ["q2"]


def test_a_model_failure_marks_the_attempt_failed(alice, client, grade):
    attempt_id = submit(client, alice["exam"], ANSWERS)
    run, _ = grade(alice["identity"], attempt_id, [RuntimeError("Gemini is down")])
    assert (run.status, run.error, run.missing) == ("grading_failed", "failed", ["q2", "q3"])
    assert "Regrade" in run.reply
    assert client.get(f"/attempts/{attempt_id}").json()["status"] == "grading_failed"


def test_the_call_limit_stops_the_run(alice, client, grade):
    attempt_id = submit(client, alice["exam"], ANSWERS)
    run, model = grade(alice["identity"], attempt_id, [[call("get_attempt")]], max_llm_calls=2)
    assert run.error == "call_limit" and run.status == "grading_failed"
    assert len(model.requests) == 2


def test_nothing_for_the_agent_means_no_model_call(alice, client, grade):
    attempt_id = submit(client, alice["exam"], {"q1": "View check"})  # written answers blank: graded at submit
    run, model = grade(alice["identity"], attempt_id, GRADE_BOTH)
    assert (run.status, run.score, run.reply) == ("graded", 2, ALREADY_GRADED_MESSAGE)
    assert model.requests == [] and not run.agent_ran


def test_a_graded_attempt_is_not_graded_again(alice, client, grade):
    attempt_id = submit(client, alice["exam"], ANSWERS)
    grade(alice["identity"], attempt_id, GRADE_BOTH)
    run, model = grade(alice["identity"], attempt_id, GRADE_BOTH)
    assert (run.status, run.reply) == ("graded", ALREADY_GRADED_MESSAGE) and model.requests == []


def test_someone_elses_attempt_is_not_graded(alice, client, grade, login_as):
    attempt_id = submit(client, alice["exam"], ANSWERS)
    login_as("bob")
    bob_session = create_session(client, create_course(client)["id"])
    bob = Identity(
        user_id=uuid.UUID(client.get("/auth/me").json()["id"]),
        course_id=uuid.UUID(bob_session["course_id"]),
        session_id=uuid.UUID(bob_session["id"]),
    )
    for identity in (bob, Identity(bob.user_id, alice["identity"].course_id, alice["identity"].session_id)):
        run, model = grade(identity, attempt_id, GRADE_BOTH)
        assert (run.error, run.reply, run.status) == ("not_found", NOT_FOUND_MESSAGE, None)
        assert model.requests == []


def test_exam_writer_sees_the_weak_topics_of_its_session(alice, client, grade, run_ingest):
    grade(alice["identity"], submit(client, alice["exam"], ANSWERS), GRADE_BOTH)  # View Service 5/8 = 62%
    # Another session of the course, with a topic of its own: not ExamWriter's business here.
    other = create_session(client, alice["session"]["course_id"], name="Final prep")
    other_lecture = upload_ok(client, other["id"], content=make_pdf(["Paxos"]))
    run_ingest(other_lecture["id"], topics=FakeTopics([("Paxos", 1, 1)]))

    async def _go():
        async with open_agent_services() as services:
            tools = {tool.__name__: tool for tool in make_exam_writer_tools(services)}
            state = initial_state(
                user_id=alice["identity"].user_id,
                course_id=alice["identity"].course_id,
                session_id=alice["identity"].session_id,
            )
            return await tools["get_weak_topics"](tool_context=SimpleNamespace(state=state))

    result = asyncio.run(_go())

    assert result["ok"]
    assert result["weak"] == [{"name": "View Service", "score_percent": 62, "points_earned": 5, "points_possible": 8}]
    assert result["untested"] == []  # Split Brain was tested (100%); Paxos is in the other session
