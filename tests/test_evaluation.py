"""Keeps the evaluation honest: the questions have to match the documents, and quality may not slip."""

import json
import sys
from pathlib import Path

import pytest

from docwise.answers import Answerer
from docwise.store import Store

EVAL = Path(__file__).parent.parent / "eval"
sys.path.insert(0, str(EVAL))

import run  # noqa: E402
from vectors import Recorded  # noqa: E402

ALL = [json.loads(line) for line in (EVAL / "questions.jsonl").read_text("utf-8").splitlines()]


@pytest.fixture(scope="module")
def sample(tmp_path_factory: pytest.TempPathFactory) -> Store:
    return run.load(tmp_path_factory.mktemp("eval"))


def test_every_expected_answer_is_in_its_document(sample: Store) -> None:
    passages = sample.passages()
    for item in ALL:
        if item["kind"] != "unknown":
            assert any(
                stored.name == item["source"]
                and item["evidence"] in stored.passage.text
                and item["expect"] in stored.passage.text
                for stored in passages
            ), item["id"]


def test_no_question_is_in_both_sets() -> None:
    questions = [item["question"].casefold() for item in ALL]
    assert len(set(questions)) == len(questions) == 120
    assert len({item["id"] for item in ALL}) == 120


@pytest.mark.parametrize(("semantic", "right", "invented"), [(False, 32, 4), (True, 43, 2)])
def test_quality_does_not_slip(sample: Store, semantic: bool, right: int, invented: int) -> None:
    found = run.measure(Answerer(sample, embedder=Recorded() if semantic else None), run.questions("test"))
    assert found.correct >= right
    assert found.unanswerable - found.declined - found.hedged <= invented
    assert found.traced == found.quoted
