"""Checking a student's answers and grading what needs no judgment.

Plain functions over the stored exam questions (dicts in the `exams.questions` format), so they're
unit-tested without a database. Multiple choice is right or wrong; a blank written answer is
worth 0. Only non-blank written answers are left for the Grader agent.
"""

from dataclasses import dataclass

MAX_ANSWER_CHARS = 5000

NO_ANSWER = "No answer given."


@dataclass(frozen=True)
class CodeGrade:
    question_id: str
    points: int
    max_points: int
    feedback: str


def check_answers(questions: list[dict], answers: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Clean the submitted answers and list every problem at once.

    Returns an answer for every question ("" when not answered, multiple choice in the choice's
    own spelling), and the problems as sentences naming the question.
    """
    by_id = {question["id"]: question for question in questions}
    errors = [f"{key}: not a question of this exam" for key in answers if key not in by_id]

    cleaned: dict[str, str] = {}
    for question_id, question in by_id.items():
        answer = answers.get(question_id, "").strip()
        if len(answer) > MAX_ANSWER_CHARS:
            errors.append(f"{question_id}: answer is longer than {MAX_ANSWER_CHARS} characters")
        elif question["type"] == "multiple_choice" and answer:
            choice = _matching_choice(question, answer)
            if choice is None:
                errors.append(f"{question_id}: answer must be one of the choices, or empty")
            answer = choice or answer
        cleaned[question_id] = answer
    return cleaned, errors


def grade_by_code(questions: list[dict], answers: dict[str, str]) -> list[CodeGrade]:
    """Grades for every multiple-choice question and every blank written answer.

    `answers` must come from check_answers (one per question, choices already matched).
    """
    grades = []
    for question in questions:
        question_id, points = question["id"], question["points"]
        answer = answers.get(question_id, "")
        if question["type"] == "multiple_choice":
            correct = question["answer"]
            if answer == correct:
                grades.append(CodeGrade(question_id, points, points, "Correct."))
            elif not answer:
                grades.append(CodeGrade(question_id, 0, points, f"{NO_ANSWER} The correct answer is: {correct}"))
            else:
                grades.append(CodeGrade(question_id, 0, points, f"Incorrect. The correct answer is: {correct}"))
        elif not answer:
            grades.append(CodeGrade(question_id, 0, points, NO_ANSWER))
    return grades


def needs_agent(questions: list[dict], answers: dict[str, str]) -> list[str]:
    """Ids of the questions only the Grader agent can grade: written questions with an answer."""
    return [q["id"] for q in questions if q["type"] != "multiple_choice" and answers.get(q["id"], "")]


def _matching_choice(question: dict, answer: str) -> str | None:
    return next((choice for choice in question["choices"] if choice.lower() == answer.lower()), None)
