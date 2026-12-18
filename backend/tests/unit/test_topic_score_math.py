"""Topic score math: percentages and which topics count as weak."""

import uuid

from app.grading.topic_scores import MIN_POINTS, TopicScore, pick_weak_topics


def score(name, earned, possible) -> TopicScore:
    return TopicScore(uuid.uuid4(), name, earned, possible, questions=1)


def test_percent_is_rounded():
    assert score("Heaps", 2, 3).percent == 67
    assert score("Heaps", 0, 0).percent == 0


def test_weak_topics_are_weakest_first_and_below_mastery():
    scores = [score("Graphs", 3, 6), score("Heaps", 1, 10), score("Hashing", 8, 10), score("Tries", 7, 10), score("Sorting", 69, 100)]
    # Tries is exactly 70% and Hashing 80%: not weak. Sorting at 69% is.
    assert [s.name for s in pick_weak_topics(scores)] == ["Heaps", "Graphs", "Sorting"]


def test_too_few_points_is_not_enough_to_call_a_topic_weak():
    assert pick_weak_topics([score("Heaps", 0, MIN_POINTS - 1)]) == []
    assert [s.name for s in pick_weak_topics([score("Heaps", 0, MIN_POINTS)])] == ["Heaps"]


def test_ties_prefer_more_evidence_then_name():
    scores = [score("B", 2, 4), score("A", 2, 4), score("C", 5, 10)]
    assert [s.name for s in pick_weak_topics(scores)] == ["C", "A", "B"]


def test_limit():
    scores = [score(f"T{i}", 0, 10) for i in range(8)]
    assert len(pick_weak_topics(scores, limit=3)) == 3
