"""Measure docwise on the questions in questions.jsonl.

python eval/run.py                 the reported numbers, on the test questions
python eval/run.py --split dev     the questions used for tuning
python eval/run.py --sweep         dev results for a range of "I don't know" thresholds
python eval/run.py --ablations     what each part of the search adds
python eval/run.py --failures      every question that went wrong
"""

import argparse
import json
import statistics
import sys
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from vectors import Recorded

from docwise.answers import Answerer
from docwise.documents import read
from docwise.search import Options
from docwise.store import Store

HERE = Path(__file__).parent
DOCUMENTS = HERE.parent / "sample" / "documents"


@dataclass
class Result:
    first: int = 0  # The right passage came first.
    top3: int = 0
    answerable: int = 0
    correct: int = 0
    refused: int = 0  # Said "I don't know" although the documents have the answer.
    unanswerable: int = 0
    declined: int = 0
    hedged: int = 0  # Showed a passage for an unanswerable question, but said it may not be the answer.
    right_hedged: int = 0
    traced: int = 0
    quoted: int = 0
    words: list[int] = field(default_factory=list)
    milliseconds: list[float] = field(default_factory=list)
    by_kind: dict[str, list[int]] = field(default_factory=lambda: defaultdict(lambda: [0, 0]))
    failures: list[str] = field(default_factory=list)

    def table(self) -> dict[str, str]:
        wrong = self.answerable - self.correct - self.refused
        return {
            "Right passage ranked first": share(self.first, self.answerable),
            "Right passage in the top 3": share(self.top3, self.answerable),
            "Answer contains the right fact": share(self.correct, self.answerable),
            '... of which shown as "not sure"': share(self.right_hedged, self.correct),
            "Wrong or incomplete answer": share(wrong, self.answerable),
            'Said "I don\'t know" by mistake': share(self.refused, self.answerable),
            'Unanswerable: said "I don\'t know"': share(self.declined, self.unanswerable),
            'Unanswerable: showed a passage as "not sure"': share(self.hedged, self.unanswerable),
            "Unanswerable: answered anyway": share(
                self.unanswerable - self.declined - self.hedged, self.unanswerable
            ),
            "Quotes found word for word in the document": share(self.traced, self.quoted),
            "Median answer length": f"{statistics.median(self.words):.0f} words" if self.words else "-",
            "Median time per question": f"{statistics.median(self.milliseconds):.1f} ms",
        }


def share(part: int, whole: int) -> str:
    return f"{part} of {whole} ({part / whole:.0%})" if whole else "-"


def load(folder: Path) -> Store:
    store = Store(folder / "eval.db")
    for path in sorted(DOCUMENTS.iterdir()):
        data = path.read_bytes()
        store.add(read(path.name, data), data)
    return store


def questions(split: str) -> list[dict[str, str]]:
    lines = (HERE / "questions.jsonl").read_text("utf-8").splitlines()
    return [question for line in lines if (question := json.loads(line))["split"] == split]


def measure(answerer: Answerer, asked: list[dict[str, str]]) -> Result:
    result = Result()
    store = answerer.store
    plain = {
        document.id: " ".join(
            sentence.text
            for stored in store.passages()
            if stored.document == document.id
            for sentence in stored.passage.sentences
        )
        for document in store.documents()
    }
    for item in asked:
        question, kind = item["question"], item["kind"]
        started = time.perf_counter()
        answer = answerer.answer(question)
        result.milliseconds.append((time.perf_counter() - started) * 1000)
        for citation in answer.citations:
            result.quoted += 1
            result.traced += citation.quote in plain[citation.document]
        ok = False
        if kind == "unknown":
            result.unanswerable += 1
            ok = answer.status != "answered"
            result.declined += ok
            result.hedged += not ok and not answer.sure
        else:
            result.answerable += 1
            ranked = [
                one.stored.name == item["source"] and item["evidence"] in one.stored.passage.text
                for one in answerer.find(question)[:3]
            ]
            result.first += ranked[:1] == [True]
            result.top3 += any(ranked)
            if answer.status != "answered":
                result.refused += 1
            else:
                # Right means the fact is there and it comes from the right document.
                ok = any(
                    citation.name == item["source"] and item["expect"] in citation.quote
                    for citation in answer.citations
                )
                result.correct += ok
                result.right_hedged += ok and not answer.sure
                result.words.append(len(answer.text.split()))
        result.by_kind[kind][0] += ok
        result.by_kind[kind][1] += 1
        if not ok:
            result.failures.append(f"{item['id']} [{kind}] {question}\n      -> {answer.text or 'unknown'}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--split", choices=["dev", "test"], default="test")
    parser.add_argument("--semantic", action="store_true", help="search by meaning too, from a recording")
    parser.add_argument("--sweep", action="store_true")
    parser.add_argument("--ablations", action="store_true")
    parser.add_argument("--failures", action="store_true")
    parser.add_argument("--at-least", type=float, metavar="SHARE", help="fail when overall accuracy is lower")
    options = parser.parse_args()

    with tempfile.TemporaryDirectory() as folder:
        store = load(Path(folder))
        embedder = Recorded() if options.semantic else None
        if options.sweep:
            for step in range(30, 95, 5):
                found = measure(Answerer(store, embedder=embedder, enough=step / 100), questions("dev"))
                total = found.correct + found.declined
                print(
                    f"{step / 100:.2f}  right {found.correct}/{found.answerable}"
                    f"  declined {found.declined}/{found.unanswerable}  overall {total}"
                )
            return 0

        asked = questions(options.split)
        if options.ablations:
            print(
                '| Search | Right passage first | Right answer | Correct "I don\'t know" |\n|---|---|---|---|'
            )
            for name, switches in {
                "Everything on": Options(),
                "Without spelling help": Options(spelling=False),
                "Without other wordings": Options(synonyms=False),
                "Without hints from the question's form": Options(hints=False),
                "Without section headings": Options(sections=False),
                "Plain BM25": Options(spelling=False, synonyms=False, hints=False, sections=False),
            }.items():
                found = measure(Answerer(store, embedder=embedder, options=switches), asked)
                cells = (found.first, found.answerable), (found.correct, found.answerable)
                cells += ((found.declined, found.unanswerable),)
                print(f"| {name} | " + " | ".join(f"{part} of {whole}" for part, whole in cells) + " |")
            return 0

        found = measure(Answerer(store, embedder=embedder), asked)
        print(
            f"{len(asked)} {options.split} questions, {len(store.passages())} passages, {'keywords and meaning' if embedder else 'keywords only'}\n"
        )
        print("| Measure | Result |\n|---|---|")
        for name, value in found.table().items():
            if embedder and name.startswith("Median time"):
                continue  # The recording skips the model's own time, so this would flatter it.
            print(f"| {name} | {value} |")
        print("\n| Kind of question | Handled correctly |\n|---|---|")
        for kind, (right, total) in found.by_kind.items():
            print(f"| {kind} | {share(right, total)} |")
        if options.failures:
            print("\n" + "\n".join(found.failures))
        accuracy = (found.correct + found.declined) / len(asked)
        if options.at_least is not None and accuracy < options.at_least:
            print(f"\nOverall accuracy {accuracy:.0%} is below {options.at_least:.0%}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
