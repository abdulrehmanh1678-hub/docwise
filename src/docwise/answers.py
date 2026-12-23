"""From a question to an answer made of quotes, or to "I don't know"."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from docwise import text
from docwise.passages import Sentence
from docwise.search import Hit, Index, Options, Query
from docwise.store import Store, StoredPassage

log = logging.getLogger("docwise")

# How much of the question a passage has to account for before it is offered as an answer.
# Chosen on the "dev" questions in eval/questions.jsonl. See eval/run.py --sweep.
ENOUGH = 0.6
RELATED = 0.25  # The same, before it is offered as "this may help" under an "I don't know".
CONTEXT_WORTH = 0.9  # A word found in the heading or title, against 1.0 in the quote itself.
PASSAGE_WORTH = 0.7  # A word found elsewhere in the passage.
RANK_FLOOR = 0.6  # The least that a passage low in the ranking keeps of its value.
SECOND_SOURCE = 0.9  # How close a second passage has to come to be quoted as well.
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
        options: Options | None = None,
        enough: float = ENOUGH,
    ) -> None:
        self.store, self.writer, self.options, self.enough = store, writer, options, enough
        self._built: tuple[int, Index] | None = None

    @property
    def index(self) -> Index:
        version = self.store.version
        built = self._built
        if built is None or built[0] != version:
            built = (version, Index(self.store.passages(), self.options))
            self._built = built
        return built[1]

    def answer(self, question: str) -> Answer:
        index = self.index
        query = index.understand(question)
        if not query.terms:
            return Answer("unclear")
        hits = index.search(query)
        found = self._quote(query, hits)
        if self.writer and hits and self._worth_asking(query, hits):
            try:
                written = self.writer.write(question, [hit.entry.stored for hit in hits])
            except Exception:  # Whatever goes wrong with the provider, the quotes still work.
                log.exception("The language model failed, so the answer uses quotes")
                written = None
            if written:
                if written.status == "unknown":
                    written.related = found.related or found.citations
                return written
        return found

    def _worth_asking(self, query: Query, hits: Sequence[Hit]) -> bool:
        """Skip the paid call when the documents share next to nothing with the question."""
        return any(
            query.coverage((hit.entry.body, 1.0), (hit.entry.context, CONTEXT_WORTH)) >= self.enough / 2
            for hit in hits
        )

    def _quote(self, query: Query, hits: Sequence[Hit]) -> Answer:
        found = sorted((_cite(query, hit, hits[0].score) for hit in hits), key=lambda one: -one.value)
        good = [one for one in found if one.covered >= self.enough]
        if not good:
            return Answer("unknown", related=[one.citation for one in found if one.covered >= RELATED][:3])
        close = [one for one in good[1:2] if one.value >= SECOND_SOURCE * good[0].value]
        citations = [one.citation for one in (good[0], *close)]
        return Answer("answered", "\n\n".join(citation.quote for citation in citations), citations)


@dataclass(slots=True)
class Candidate:
    citation: Citation
    covered: float  # How much of the question the quote and its surroundings account for.
    value: float  # The same, adjusted for how well the search ranked the passage.


def _cite(query: Query, hit: Hit, top: float) -> Candidate:
    """Pick the sentence that fits best and quote it with the rest of its paragraph."""
    entry, stored = hit.entry, hit.entry.stored
    sentences = stored.passage.sentences

    def fit(position: int) -> float:
        own = query.coverage((entry.sentences[position], 1.0), quote=sentences[position].text)
        return own if own else -1.0

    best = max(range(len(sentences)), key=lambda position: (fit(position), -position))
    quoted = _around(query, sentences, best)
    start = sentences.index(quoted[0])
    words = set().union(*entry.sentences[start : start + len(quoted)])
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
    return Candidate(citation, covered, covered * (RANK_FLOOR + (1 - RANK_FLOOR) * hit.score / top))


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
