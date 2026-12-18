"""POST /sessions/{id}/exams and POST /attempts/{id}/grade, with a scripted model (no API cost)."""

import pytest
from redis import Redis

from app.config import get_settings
from app.main import app
from tests.helpers import FakeTopics, ScriptedModel, call, create_course, create_session, make_pdf, say, upload_ok


@pytest.fixture
def alice(client, login_as, run_ingest) -> dict:
    login_as("alice")
    session = create_session(client, create_course(client, "EECS 491")["id"])
    lecture = upload_ok(client, session["id"], filename="Lecture 5.pdf", content=make_pdf(["a", "The view service"]))
    run_ingest(lecture["id"], topics=FakeTopics([("View Service", 1, 2)]))
    assert client.post(f"/sessions/{session['id']}/start").status_code == 200
    return {"session": session, "lecture": lecture["id"]}


@pytest.fixture
def scripted(client):
    """scripted(script) makes the agents run on a fake model for this test."""

    def _use(script) -> ScriptedModel:
        app.state.agent_model = ScriptedModel(script=script)
        return app.state.agent_model

    yield _use
    app.state.agent_model = None


def exam_script(lecture) -> list:
    source = [{"document_id": lecture, "page": 2}]
    questions = [
        {"type": "multiple_choice", "topic": "View Service", "points": 2, "prompt": "Who picks the primary?",
         "choices": ["The client", "The view service"], "answer": "The view service", "sources": source},
        {"type": "short_answer", "topic": "View Service", "points": 4, "prompt": "Why wait for the backup?",
         "answer": "So no update is lost.", "rubric": ["No lost updates"], "sources": source},
    ]
    return [[call("save_exam", title="Quiz", questions=questions)], [say("Your quiz is ready: 2 questions.")]]


def test_write_then_take_then_grade(client, alice, scripted):
    scripted(exam_script(alice["lecture"]))
    written = client.post(f"/sessions/{alice['session']['id']}/exams", json={"request": "a quick quiz"})
    assert written.status_code == 200
    body = written.json()
    assert body["reply"] == "Your quiz is ready: 2 questions." and body["error"] is None
    exam_id = body["exam_id"]
    assert client.get(f"/exams/{exam_id}").json()["request"] == "a quick quiz"

    attempt = client.post(f"/exams/{exam_id}/attempts", json={"answers": {"q1": "The client", "q2": "No update lost"}})
    attempt_id = attempt.json()["attempt_id"]
    scripted([[call("get_attempt")], [call("record_grade", question_id="q2", points=4, feedback="Right.")], [say("Done")]])

    graded = client.post(f"/attempts/{attempt_id}/grade")

    assert graded.status_code == 200
    assert graded.json() | {"reply": None} == {"status": "graded", "score": 4, "max_score": 6, "reply": None, "error": None}
    assert client.get(f"/attempts/{attempt_id}").json()["questions"][1]["result"]["feedback"] == "Right."


def test_exams_need_a_started_session(client, alice, scripted):
    draft = create_session(client, alice["session"]["course_id"], name="Draft")
    model = scripted([[say("unused")]])
    assert client.post(f"/sessions/{draft['id']}/exams", json={"request": "quiz"}).status_code == 409
    assert model.requests == []


def test_one_agent_run_at_a_time_per_session(client, alice, scripted):
    model = scripted([[say("unused")]])
    redis = Redis.from_url(get_settings().redis_url)
    key = f"chatlock:{alice['session']['id']}"
    redis.set(key, "someone else", ex=60)
    try:
        response = client.post(f"/sessions/{alice['session']['id']}/exams", json={"request": "quiz"})
        assert response.status_code == 409 and "try again" in response.json()["detail"]
        assert model.requests == []
    finally:
        redis.delete(key)
        redis.close()


def test_the_lock_is_released_after_a_run(client, alice, scripted):
    scripted([[say("I couldn't write that.")]])
    for _ in range(2):
        assert client.post(f"/sessions/{alice['session']['id']}/exams", json={"request": "quiz"}).status_code == 200


def test_other_users_cannot_run_agents_on_my_things(client, alice, scripted, login_as):
    scripted(exam_script(alice["lecture"]))
    exam_id = client.post(f"/sessions/{alice['session']['id']}/exams", json={"request": "quiz"}).json()["exam_id"]
    attempt_id = client.post(f"/exams/{exam_id}/attempts", json={"answers": {"q2": "x"}}).json()["attempt_id"]
    login_as("bob")
    assert client.post(f"/sessions/{alice['session']['id']}/exams", json={"request": "quiz"}).status_code == 404
    assert client.post(f"/attempts/{attempt_id}/grade").status_code == 404
