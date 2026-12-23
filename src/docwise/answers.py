"""From a question to an answer made of quotes, or to "I don't know"."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from threading import Lock
from typing import Literal, Protocol

from docwise import text
from docwise.passages import Sentence
from docwise.search import Entry, Hit, Index, Options, Query
from docwise.semantic import Embedder, Meanings
from docwise.store import Store, StoredPassage

log = logging.getLogger("docwise")

# How much of the question a passage has to account for before it is offered as an answer.
# Chosen on the "dev" questions in eval/questions.jsonl. See eval/run.py --sweep.
ENOUGH = 0.6
RELATED = 0.25  # The same, before it is offered as a link under an "I don't know".
CONTEXT_WORTH = 0.9  # A word found in the heading or title, against 1.0 in the quote itself.
PASSAGE_WORTH = 0.7  # A word found elsewhere in the passage.
RANK_FLOOR = 0.6  # The least that a passage low in the ranking keeps of its value.
SECOND_SOURCE = 0.9  # How close a second passage has to come to be quoted as well.

# With the embedding model: how closeness in meaning turns into confidence, and its share in the whole.
ENOUGH_WITH_MEANING = 0.45
RELATED_WITH_MEANING = 0.35
# Below this, a quote is shown as "the closest passage" and not as the answer. It is the lowest threshold
# that keeps 17 of the 18 unanswerable tuning questions from being answered. Keywords alone reach that at ENOUGH.
SURE_WITH_MEANING = 0.6
FAR, NEAR = 0.5, 0.75
MEANING_SHARE = 0.5
NEAREST = 5

QUOTE_WORDS = 60
TABLE_ROWS = 12


@dataclass(slots=True)
class Citation:
    document: int
    name: str
    title: str
    section: str
    page: int | None
    sentences: list[Sentence]
    key: int  # The number of the sentence that matched best.

    @property
    def quote(self) -> str:
        return " ".join(sentence.text for sentence in self.sentences)

    @property
    def url(self) -> str:
        first, last = self.sentences[0].number, self.sentences[-1].number
        return f"/documents/{self.document}?from={first}&to={last}#s{first}"


@dataclass(slots=True)
class Statement:
    """A sentence that a language model wrote, and which citation (from 1) backs it."""

    text: str
    citation: int


@dataclass(slots=True)
class Answer:
    # "unclear" means there was nothing to look up, as in "hello".
    status: Literal["answered", "unknown", "unclear"]
    text: str = ""
    sure: bool = True  # False when the quotes may not settle the question.
    citations: list[Citation] = field(default_factory=list)
    # When there is no answer: places in the documents that come closest, offered as links only.
    related: list[Citation] = field(default_factory=list)
    statements: list[Statement] = field(default_factory=list)
    written_by: Literal["quotes", "model"] = "quotes"


class Writer(Protocol):
    """Turns passages into a worded answer. Returns None when it has no usable answer to give."""

    def write(self, question: str, passages: Sequence[StoredPassage]) -> Answer | None: ...


class Answerer:
    def __init__(
        self,
        store: Store,
        writer: Writer | None = None,
        embedder: Embedder | None = None,
        options: Options | None = None,
        enough: float | None = None,
    ) -> None:
        self.store, self.writer, self.embedder, self.options = store, writer, embedder, options
        self.enough = enough if enough is not None else ENOUGH_WITH_MEANING if embedder else ENOUGH
        self.sure = max(self.enough, SURE_WITH_MEANING if embedder else ENOUGH)
        self._built: tuple[int, Index, Meanings | None] | None = None
        self._building = Lock()

    def _current(self) -> tuple[Index, Meanings | None]:
        """The index of the documents as they are now, built again after a change."""
        with self._building:
            version = self.store.version
            if self._built is None or self._built[0] != version:
                passages = self.store.passages()
                meanings = Meanings(self.store, self.embedder, passages) if self.embedder else None
                self._built = (version, Index(passages, self.options), meanings)
            return self._built[1], self._built[2]

    def find(self, question: str) -> list[Candidate]:
        """The best quotes for a question, best first, however weak they are."""
        index, meanings = self._current()
        query = index.understand(question)
        hits = index.search(query)
        found = [_cite(query, hit, hits[0].score) for hit in hits]
        if meanings:
            closeness = meanings.compare(question)
            nearest = sorted(range(len(closeness)), key=lambda number: -closeness[number])[:NEAREST]
            # The nearest paragraphs join in, also when they share no word with the question.
            for unit in (meanings.units[number] for number in nearest):
                entry = index.entries[unit.entry]
                found.append(_candidate(query, entry, _best(query, entry, range(unit.start, unit.stop))))
            places = {
                (index.entries[unit.entry].stored.id, position): close
                for unit, close in zip(meanings.units, closeness, strict=True)
                for position in range(unit.start, unit.stop)
            }
            for one in found:
                one.confidence = one.value = _blend(one.covered, places[one.stored.id, one.best])
        found.sort(key=lambda one: (-one.value, one.stored.id))
        best: dict[int, Candidate] = {}
        for one in found:
            best.setdefault(one.stored.id, one)
        return list(best.values())

    def answer(self, question: str) -> Answer:
        if not self._current()[0].understand(question).terms:
            return Answer("unclear")
        found = self.find(question)
        quoted = self._quote(found)
        # The paid call is skipped when the documents have next to nothing to do with the question.
        if self.writer and found and max(one.confidence for one in found) >= self.enough / 2:
            try:
                written = self.writer.write(question, [one.stored for one in found[:5]])
            except Exception:  # Whatever goes wrong with the provider, the quotes still work.
                log.exception("The language model failed, so the answer uses quotes")
                written = None
            if written:
                if written.status == "unknown":
                    written.related = quoted.related or quoted.citations
                return written
        return quoted

    def _quote(self, found: Sequence[Candidate]) -> Answer:
        good = [one for one in found if one.confidence >= self.enough]
        if not good:
            least = RELATED_WITH_MEANING if self.embedder else RELATED
            return Answer("unknown", related=[one.citation for one in found if one.confidence >= least][:3])
        close = [one for one in good[1:2] if one.value >= SECOND_SOURCE * good[0].value]
        citations = [one.citation for one in (good[0], *close)]
        text = "\n\n".join(citation.quote for citation in citations)
        return Answer("answered", text, good[0].confidence >= self.sure, citations)


@dataclass(slots=True)
class Candidate:
    stored: StoredPassage
    citation: Citation
    best: int  # Position of the best sentence in the passage.
    covered: float  # How much of the question the quote and its surroundings account for.
    confidence: float
    value: float  # The confidence, adjusted for how well the search ranked the passage.


def _blend(covered: float, closeness: float) -> float:
    meaning = min(1.0, max(0.0, (closeness - FAR) / (NEAR - FAR)))
    return MEANING_SHARE * meaning + (1 - MEANING_SHARE) * covered


def _cite(query: Query, hit: Hit, top: float) -> Candidate:
    """Pick the sentence that fits best and quote it with the rest of its paragraph."""
    sentences = hit.entry.stored.passage.sentences
    one = _candidate(query, hit.entry, _best(query, hit.entry, range(len(sentences))))
    one.value = one.confidence * (RANK_FLOOR + (1 - RANK_FLOOR) * hit.score / top)
    return one


def _best(query: Query, entry: Entry, positions: range) -> int:
    sentences = entry.stored.passage.sentences

    def fit(position: int) -> float:
        own = query.coverage((entry.sentences[position], 1.0), quote=sentences[position].text)
        return own if own else -1.0

    return max(positions, key=lambda position: (fit(position), -position))


def _candidate(query: Query, entry: Entry, best: int) -> Candidate:
    stored, sentences = entry.stored, entry.stored.passage.sentences
    quoted = _around(query, sentences, best)
    start = sentences.index(quoted[0])
    words: set[str] = set().union(*entry.sentences[start : start + len(quoted)])
    citation = Citation(
        stored.document,
        stored.name,
        stored.title,
        stored.passage.section,
        stored.passage.page,
        quoted,
        sentences[best].number,
    )
    covered = query.coverage(
        (words, 1.0), (entry.context, CONTEXT_WORTH), (entry.body, PASSAGE_WORTH), quote=citation.quote
    )
    return Candidate(stored, citation, best, covered, covered, covered)


def _around(query: Query, sentences: list[Sentence], best: int) -> list[Sentence]:
    chosen = sentences[best]
    if chosen.cells:
        values = {term for _, value in chosen.cells for term in text.terms(value)}
        if query.coverage((values, 1.0)) > 0:
            return [chosen]
        # The question is about the table, not one row of it: "What are your opening hours?"
        return _run(sentences, best, lambda sentence: bool(sentence.cells))[:TABLE_ROWS]
    paragraph = _run(sentences, best, lambda sentence: sentence.block == chosen.block)
    while sum(len(sentence.text.split()) for sentence in paragraph) > QUOTE_WORDS and len(paragraph) > 1:
        # Trim whichever end is further from the sentence that matched.
        at = paragraph.index(chosen)
        paragraph.pop(0 if at > len(paragraph) - 1 - at else -1)
    return paragraph


def _run(sentences: list[Sentence], best: int, belongs: Callable[[Sentence], bool]) -> list[Sentence]:
    start = end = best
    while start > 0 and belongs(sentences[start - 1]):
        start -= 1
    while end + 1 < len(sentences) and belongs(sentences[end + 1]):
        end += 1
    return sentences[start : end + 1]
