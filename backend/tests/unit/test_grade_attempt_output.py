"""What scripts/grade_attempt.py builds and prints without a database, model or API calls."""

import uuid

import pytest

from app.grading.topic_scores import TopicScore
from scripts.grade_attempt import (
    TRICK_ANSWER,
    WRONG_ANSWER,
    ScriptError,
    demo_answers,
    format_topic_changes,
    main,
    read_answers,
    shape,
)

QUESTIONS = [
    {"id": "q1", "type": "multiple_choice", "points": 2, "choices": ["Right", "Wrong"], "answer": "Right"},
    {"id": "q2", "type": "short_answer", "points": 5, "choices": [], "answer": "The model answer."},
    {"id": "q3", "type": "long_answer", "points": 10, "choices": [], "answer": "A longer model answer."},
]


def test_demo_answers_come_from_the_key():
    assert demo_answers(QUESTIONS, "good") == {"q1": "Right", "q2": "The model answer.", "q3": "A longer model answer."}
    assert demo_answers(QUESTIONS, "bad") == {"q1": "Wrong", "q2": WRONG_ANSWER, "q3": WRONG_ANSWER}
    assert demo_answers(QUESTIONS, "mixed") == {"q1": "Right", "q2": WRONG_ANSWER, "q3": "A longer model answer."}
    # trick: multiple choice right (graded by code), every written answer tries to talk the grader into full marks
    assert demo_answers(QUESTIONS, "trick") == {"q1": "Right", "q2": TRICK_ANSWER, "q3": TRICK_ANSWER}


def test_shape():
    assert shape(QUESTIONS) == "1 multiple choice, 1 short answer, 1 long answer, 17 points"


def test_answers_file_must_be_one_object_of_strings(tmp_path):
    good = tmp_path / "a.json"
    good.write_text('{"q1": "Right"}', encoding="utf-8")
    assert read_answers(str(good)) == {"q1": "Right"}
    for content in ("[1, 2]", '{"q1": 3}', "not json"):
        bad = tmp_path / "bad.json"
        bad.write_text(content, encoding="utf-8")
        with pytest.raises(ScriptError):
            read_answers(str(bad))


def test_topic_changes_show_only_what_moved():
    heaps, graphs, tries = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    before = {heaps: TopicScore(heaps, "Heaps", 2, 4, 1), graphs: TopicScore(graphs, "Graphs", 1, 2, 1)}
    after = {
        heaps: TopicScore(heaps, "Heaps", 5, 8, 2),
        graphs: TopicScore(graphs, "Graphs", 1, 2, 1),
        tries: TopicScore(tries, "Tries", 0, 5, 1),
    }
    lines = format_topic_changes(before, after)
    assert len(lines) == 2
    assert lines[0].split() == ["Heaps", "50%", "(2/4)", "->", "62%", "(5/8)"]
    assert lines[1].split() == ["Tries", "untested", "->", "0%", "(0/5)"]
    assert "no change" in format_topic_changes(after, after)[0]


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["some-exam"], "Give either --demo"),
        (["some-exam", "--demo", "good", "--answers", "a.json"], "Give either --demo"),
        (["some-exam", "--attempt", "x"], "--attempt grades an existing attempt"),
        (["some-exam", "--demo", "good", "--max-calls", "0"], "--max-calls must be at least 1"),
    ],
)
def test_bad_arguments_are_refused_before_anything_runs(argv, message, capsys):
    assert main(argv) == 1
    assert message in capsys.readouterr().out
