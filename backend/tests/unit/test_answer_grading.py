"""Answer checks and the grading done by plain code (multiple choice, blank answers)."""

from app.grading.answers import MAX_ANSWER_CHARS, CodeGrade, check_answers, grade_by_code, needs_agent

QUESTIONS = [
    {"id": "q1", "type": "multiple_choice", "points": 2, "choices": ["Client retries", "View check"], "answer": "View check"},
    {"id": "q2", "type": "multiple_choice", "points": 1, "choices": ["Yes", "No"], "answer": "No"},
    {"id": "q3", "type": "short_answer", "points": 5, "choices": []},
    {"id": "q4", "type": "long_answer", "points": 10, "choices": []},
]


def test_answers_are_cleaned_and_every_question_gets_one():
    cleaned, errors = check_answers(QUESTIONS, {"q1": "  view CHECK ", "q3": "  Because the primary died. "})
    assert errors == []
    # Choices take the choice's own spelling; missing questions are blank.
    assert cleaned == {"q1": "View check", "q2": "", "q3": "Because the primary died.", "q4": ""}


def test_all_problems_are_reported_at_once():
    _, errors = check_answers(QUESTIONS, {"q1": "Maybe", "q4": "x" * (MAX_ANSWER_CHARS + 1), "q9": "?"})
    assert errors == [
        "q9: not a question of this exam",
        "q1: answer must be one of the choices, or empty",
        f"q4: answer is longer than {MAX_ANSWER_CHARS} characters",
    ]


def test_multiple_choice_and_blank_written_answers_are_graded_by_code():
    answers = {"q1": "View check", "q2": "Yes", "q3": "", "q4": "A long essay"}
    assert grade_by_code(QUESTIONS, answers) == [
        CodeGrade("q1", 2, 2, "Correct."),
        CodeGrade("q2", 0, 1, "Incorrect. The correct answer is: No"),
        CodeGrade("q3", 0, 5, "No answer given."),
    ]  # q4 has an answer: left for the Grader agent


def test_blank_multiple_choice_scores_zero_and_shows_the_answer():
    (grade, *_) = grade_by_code(QUESTIONS, {"q1": "", "q2": "", "q3": "", "q4": ""})
    assert grade == CodeGrade("q1", 0, 2, "No answer given. The correct answer is: View check")


def test_only_answered_written_questions_need_the_agent():
    assert needs_agent(QUESTIONS, {"q1": "View check", "q3": "", "q4": "An answer"}) == ["q4"]
    assert needs_agent(QUESTIONS, {"q1": "View check"}) == []
