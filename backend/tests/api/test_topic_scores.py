"""Topic scores on GET /courses/{id}/topics and GET /courses/{id}/weak-topics.

Exams here are graded by plain code (multiple choice, blank written answers), so no agent runs.
"""

import pytest

from tests.helpers import FakeTopics, create_course, create_session, make_pdf, upload_ok


@pytest.fixture
def setup(client, login_as, run_ingest) -> dict:
    """Alice's started session: a 4-page lecture on Split Brain (1-2), View Service (2-3), Paxos (4)."""
    login_as("alice")
    course = create_course(client, "EECS 491")
    session = create_session(client, course["id"])
    lecture = upload_ok(client, session["id"], content=make_pdf(["a", "b", "c", "d"]))
    run_ingest(lecture["id"], topics=FakeTopics([("Split Brain", 1, 2), ("View Service", 2, 3), ("Paxos", 4, 4)]))
    assert client.post(f"/sessions/{session['id']}/start").status_code == 200
    return {"course": course, "session": session, "lecture": lecture["id"]}


def mc(document_id, topic, points=2) -> dict:
    return {
        "type": "multiple_choice",
        "topic": topic,
        "points": points,
        "prompt": f"A question on {topic}",
        "choices": ["Right", "Wrong"],
        "answer": "Right",
        "sources": [{"document_id": document_id, "page": 1}],
    }


def short(document_id, topic, points=5) -> dict:
    return {
        "type": "short_answer",
        "topic": topic,
        "points": points,
        "prompt": f"Explain {topic}",
        "answer": "Because.",
        "rubric": ["Says why"],
        "sources": [{"document_id": document_id, "page": 1}],
    }


@pytest.fixture
def quiz(setup, save_exam) -> str:
    """q1-q3: Split Brain (2 points each); q4-q5: View Service (2 points each)."""
    lecture = setup["lecture"]
    questions = [mc(lecture, "Split Brain")] * 3 + [mc(lecture, "View Service")] * 2
    return str(save_exam(setup["session"]["id"], {"title": "Quiz", "questions": questions}).exam_id)


def submit(client, exam_id, answers) -> dict:
    response = client.post(f"/exams/{exam_id}/attempts", json={"answers": answers})
    assert response.status_code == 201, response.text
    return response.json()


def scores(client, course_id) -> dict[str, tuple]:
    topics = client.get(f"/courses/{course_id}/topics").json()
    return {t["name"]: (t["score"], t["points_earned"], t["points_possible"]) for t in topics}


def test_untested_topics_have_no_score(client, setup):
    assert scores(client, setup["course"]["id"]) == {
        "Paxos": (None, 0, 0),
        "Split Brain": (None, 0, 0),
        "View Service": (None, 0, 0),
    }


def test_scores_add_up_per_topic_and_only_the_first_attempt_counts(client, setup, quiz):
    submit(client, quiz, {"q1": "Right", "q2": "Wrong", "q4": "Right", "q5": "Right"})
    submit(client, quiz, {f"q{i}": "Right" for i in range(1, 6)})  # retake after seeing the key: not counted

    assert scores(client, setup["course"]["id"]) == {
        "Paxos": (None, 0, 0),
        "Split Brain": (33, 2, 6),
        "View Service": (100, 4, 4),
    }


def test_weak_topics_and_untested_topics(client, setup, quiz):
    submit(client, quiz, {"q1": "Right", "q4": "Right", "q5": "Right"})

    response = client.get(f"/courses/{setup['course']['id']}/weak-topics")

    assert response.status_code == 200
    body = response.json()
    assert body["weak"] == [
        {"name": "Split Brain", "score": 33, "points_earned": 2, "points_possible": 6, "questions": 3}
    ]  # View Service is at 100%
    assert body["untested"] == ["Paxos"]
    assert "70%" in body["rule"]


def test_attempts_still_waiting_for_the_grader_dont_count(client, setup, save_exam):
    lecture = setup["lecture"]
    exam_id = str(
        save_exam(
            setup["session"]["id"],
            {"title": "Mixed", "questions": [mc(lecture, "Paxos", points=4), short(lecture, "Paxos")]},
        ).exam_id
    )
    waiting = submit(client, exam_id, {"q1": "Right", "q2": "Because the leader failed."})
    assert waiting["status"] == "submitted"
    assert scores(client, setup["course"]["id"])["Paxos"] == (None, 0, 0)

    # The first *graded* attempt counts (the key of the waiting one was never shown).
    submit(client, exam_id, {"q1": "Wrong", "q2": ""})
    assert scores(client, setup["course"]["id"])["Paxos"] == (0, 0, 9)


def test_scores_are_per_course(client, setup, quiz, login_as):
    submit(client, quiz, {"q1": "Right"})
    other = create_course(client, "EECS 281")
    assert client.get(f"/courses/{other['id']}/topics").json() == []
    assert client.get(f"/courses/{other['id']}/weak-topics").json()["weak"] == []

    login_as("bob")
    assert client.get(f"/courses/{setup['course']['id']}/weak-topics").status_code == 404
