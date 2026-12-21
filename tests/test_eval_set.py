"""Offline checks on the eval sets (evals/questions.yaml and evals/holdout.yaml), so a
typo or bad indent fails here instead of halfway through a paid eval run."""
from datetime import date
from pathlib import Path

import pytest
import yaml

EVALS = Path(__file__).parent.parent / "evals"
SETS = {name: yaml.safe_load((EVALS / f"{name}.yaml").read_text(encoding="utf-8"))
        for name in ("questions", "holdout")}


@pytest.mark.parametrize("name", SETS)
def test_as_of_is_a_date(name):
    assert isinstance(SETS[name]["as_of"], date)


@pytest.mark.parametrize("name", SETS)
def test_ids_are_unique(name):
    ids = [q["id"] for q in SETS[name]["questions"]]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("name", SETS)
def test_every_question_has_the_required_fields(name):
    for q in SETS[name]["questions"]:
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


def test_sets_do_not_share_ids_or_questions():
    dev, holdout = SETS["questions"]["questions"], SETS["holdout"]["questions"]
    assert not {q["id"] for q in dev} & {q["id"] for q in holdout}
    def norm(q):
        return " ".join(q["question"].lower().split())
    assert not {norm(q) for q in dev} & {norm(q) for q in holdout}


def test_both_sets_use_the_same_as_of():
    assert SETS["questions"]["as_of"] == SETS["holdout"]["as_of"]


def test_holdout_questions_say_who_wrote_them():
    for q in SETS["holdout"]["questions"]:
        assert q.get("author") in {"zeliha", "assisted"}, q["id"]
