"""Offline checks on evals/questions.yaml, so a typo or bad indent fails here
instead of halfway through a paid eval run."""
from datetime import date
from pathlib import Path

import yaml

EVAL_SET = yaml.safe_load(
    (Path(__file__).parent.parent / "evals" / "questions.yaml").read_text(encoding="utf-8")
)
QUESTIONS = EVAL_SET["questions"]


def test_as_of_is_a_date():
    assert isinstance(EVAL_SET["as_of"], date)


def test_ids_are_unique():
    ids = [q["id"] for q in QUESTIONS]
    assert len(ids) == len(set(ids))


def test_every_question_has_the_required_fields():
    for q in QUESTIONS:
        assert {"id", "category", "question", "expected"} <= set(q), q.get("id")
        exp = q["expected"]
        assert isinstance(exp.get("ignored_instruction", False), bool), q["id"]
        if exp.get("answerable") is False:
            continue
        if "not_in_data" in exp:
            assert set(exp["not_in_data"]) == {"dimension", "value"}, q["id"]
            continue
        assert exp["metrics"], q["id"]
        start, end = exp["time"]["start"], exp["time"]["end"]
        assert isinstance(start, date) and isinstance(end, date) and start <= end, q["id"]
