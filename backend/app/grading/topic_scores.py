"""Topic score math (plain code): percentages and which topics count as weak.

A topic's score is points earned / points possible over its questions in the counted attempts
(the first graded attempt of each exam; see services/topic_scores.py).
"""

import uuid
from dataclasses import dataclass

MIN_POINTS = 4  # fewer points possible than this: one question isn't enough to call a topic weak
MASTERED = 0.7  # 70% or more: not weak
WEAK_LIMIT = 5


@dataclass(frozen=True)
class TopicScore:
    topic_id: uuid.UUID
    name: str
    points_earned: int
    points_possible: int
    questions: int  # graded questions on this topic, over the counted attempts

    @property
    def percent(self) -> int:
        return round(100 * self.points_earned / self.points_possible) if self.points_possible else 0


def pick_weak_topics(scores: list[TopicScore], limit: int = WEAK_LIMIT) -> list[TopicScore]:
    """The lowest-scoring topics below MASTERED, weakest first, among those with enough points
    to judge. Ties: more points possible first (more evidence), then by name."""
    candidates = [
        s for s in scores if s.points_possible >= MIN_POINTS and s.points_earned < MASTERED * s.points_possible
    ]
    candidates.sort(key=lambda s: (s.points_earned / s.points_possible, -s.points_possible, s.name))
    return candidates[:limit]
