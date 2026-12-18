"""Submitting answers to an exam and reading the results (step 5a: plain-code grading only)."""

import pytest

from tests.helpers import FakeTopics, create_course, create_session, make_pdf, upload_ok


@pytest.fixture
def setup(client, login_as, run_ingest) -> dict:
    """Alice's started session with a 3-page lecture (topics Split Brain, View Service)."""
    login_as("alice")
    course = create_course(client, "EECS 491")
    session = create_session(client, course["id"])
    lecture = upload_ok(client, session["id"], filename="Lecture 5.pdf", content=make_pdf(["a", "b", "c"]))
    run_ingest(lecture["id"], topics=FakeTopics([("Split Brain", 1, 2), ("View Service", 2, 3)]))
    assert client.post(f"/sessions/{session['id']}/start").status_code == 200
    return {"session": session, "lecture": lecture["id"]}


def mc(document_id, **overrides) -> dict:
    question = {
        "type": "multiple_choice",
        "topic": "Split Brain",
        "points": 2,
        "prompt": "What prevents split brain?",
        "choices": ["Client retries", "The backup confirms the current view"],
        "answer": "The backup confirms the current view",
        "sources": [{"document_id": document_id, "page": 1}],
    }
    return question | overrides


def written(document_id, **overrides) -> dict:
    question = {
        "type": "short_answer",
        "topic": "View Service",
        "points": 5,
        "prompt": "Why must the backup know if the view changed?",
        "answer": "A view change means the primary was declared dead.",
        "rubric": ["Primary declared dead", "Backup gets promoted"],
        "sources": [{"document_id": document_id, "page": 2}],
    }
    return question | overrides


@pytest.fixture
def mc_exam(setup, save_exam) -> str:
    """Two multiple-choice questions (2 + 1 points): plain code grades everything."""
    lecture = setup["lecture"]
    result = save_exam(
        setup["session"]["id"],
        {"title": "Quiz", "questions": [mc(lecture), mc(lecture, points=1, choices=["Yes", "No"], answer="No")]},
    )
    return str(result.exam_id)


@pytest.fixture
def mixed_exam(setup, save_exam) -> str:
    """One multiple-choice question (2 points) and one short answer (5 points)."""
    lecture = setup["lecture"]
    result = save_exam(setup["session"]["id"], {"title": "Midterm", "questions": [mc(lecture), written(lecture)]})
    return str(result.exam_id)


def submit(client, exam_id, answers):
    return client.post(f"/exams/{exam_id}/attempts", json={"answers": answers})


def test_multiple_choice_only_exam_is_graded_at_once(client, setup, mc_exam):
    response = submit(client, mc_exam, {"q1": "the backup confirms the current view", "q2": "Yes"})

    assert response.status_code == 201
    assert response.json()["status"] == "graded"
    body = client.get(f"/attempts/{response.json()['attempt_id']}").json()
    assert (body["status"], body["score"], body["max_score"], body["exam_title"]) == ("graded", 2, 3, "Quiz")
    assert body["graded_at"] is not None
    first, second = body["questions"]
    assert first["your_answer"] == "The backup confirms the current view"  # stored with the choice's spelling
    assert first["result"] == {
        "points_earned": 2,
        "correct": True,
        "feedback": "Correct.",
        "citations": [],
        "answer": "The backup confirms the current view",
        "rubric": [],
        "sources": [{"document_id": setup["lecture"], "page": 1}],
    }
    assert (second["result"]["points_earned"], second["result"]["correct"]) == (0, False)
    assert second["result"]["feedback"] == "Incorrect. The correct answer is: No"


def test_written_answers_wait_for_the_grader_and_the_key_stays_hidden(client, mixed_exam, db_fetch_all):
    response = submit(client, mixed_exam, {"q1": "Client retries", "q2": "The primary was declared dead."})

    assert response.status_code == 201
    attempt_id = response.json()["attempt_id"]
    assert response.json()["status"] == "submitted"

    detail = client.get(f"/attempts/{attempt_id}")
    body = detail.json()
    assert (body["status"], body["score"], body["max_score"]) == ("submitted", None, 7)
    assert [q["your_answer"] for q in body["questions"]] == ["Client retries", "The primary was declared dead."]
    assert all(q["result"] is None for q in body["questions"])
    for secret in ("Primary declared dead", "A view change means", "Incorrect", "rubric"):
        assert secret not in detail.text

    # The multiple-choice grade is already stored, with the question's topic; q2 waits for the agent.
    grades = db_fetch_all(
        "SELECT g.question_id, g.points, g.max_points, g.graded_by, t.name AS topic "
        "FROM attempt_grades g JOIN topics t ON t.id = g.topic_id WHERE g.attempt_id = :id",
        id=attempt_id,
    )
    assert grades == [{"question_id": "q1", "points": 0, "max_points": 2, "graded_by": "code", "topic": "Split Brain"}]


def test_blank_written_answers_score_zero_without_the_grader(client, mixed_exam):
    response = submit(client, mixed_exam, {"q1": "The backup confirms the current view", "q2": "   "})

    assert response.json()["status"] == "graded"
    body = client.get(f"/attempts/{response.json()['attempt_id']}").json()
    assert (body["score"], body["max_score"]) == (2, 7)
    written_result = body["questions"][1]["result"]
    assert written_result["feedback"] == "No answer given."
    assert written_result["rubric"] == ["Primary declared dead", "Backup gets promoted"]  # key shown once graded


def test_bad_answers_are_all_reported_and_nothing_is_saved(client, mixed_exam, db_fetch_all):
    response = submit(client, mixed_exam, {"q1": "Maybe", "q7": "?"})

    assert response.status_code == 422
    assert response.json()["detail"] == [
        "q7: not a question of this exam",
        "q1: answer must be one of the choices, or empty",
    ]
    assert db_fetch_all("SELECT id FROM attempts") == []


def test_attempts_are_listed_newest_first(client, mc_exam):
    first = submit(client, mc_exam, {"q1": "Client retries"}).json()["attempt_id"]
    second = submit(client, mc_exam, {"q1": "The backup confirms the current view", "q2": "No"}).json()["attempt_id"]

    response = client.get(f"/exams/{mc_exam}/attempts")

    assert response.status_code == 200
    assert [(a["id"], a["score"]) for a in response.json()] == [(second, 3), (first, 0)]


def test_other_users_cannot_submit_or_see_my_attempts(client, mc_exam, login_as):
    attempt_id = submit(client, mc_exam, {"q1": "Client retries"}).json()["attempt_id"]

    login_as("bob")
    assert submit(client, mc_exam, {"q1": "Client retries"}).status_code == 404
    assert client.get(f"/exams/{mc_exam}/attempts").status_code == 404
    assert client.get(f"/attempts/{attempt_id}").status_code == 404


def test_unknown_attempt_is_404(client, setup):
    assert client.get("/attempts/00000000-0000-0000-0000-000000000000").status_code == 404


def test_deleting_the_session_deletes_attempts_and_grades(client, setup, mc_exam, db_fetch_all):
    submit(client, mc_exam, {"q1": "Client retries"})
    assert client.delete(f"/sessions/{setup['session']['id']}").status_code == 204
    assert db_fetch_all("SELECT id FROM attempts") == []
    assert db_fetch_all("SELECT attempt_id FROM attempt_grades") == []
