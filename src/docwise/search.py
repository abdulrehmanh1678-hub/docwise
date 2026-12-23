"""Finding passages. BM25 over stemmed words, with help for misspelt words and other wordings."""

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from docwise import text
from docwise.store import StoredPassage

# BM25's usual constants. Titles and headings count, but less than the words of the passage itself.
K1, B = 1.2, 0.6
TITLE_WEIGHT, SECTION_WEIGHT = 0.4, 1.0

SPELLING_WEIGHT = 0.85
SYNONYM_WEIGHT = 0.8
HINT_BONUS = 1.2
HINT_WEIGHT = 1.0  # Against the average weight of the words in the question.
COMMON_WEIGHT = 0.3

_MONEY = r"[£$€¥]\s?\d|\b\d[\d,.]*\s?(?:pounds|dollars|euros|pence|gbp|usd|eur|pkr|rs)\b|\bfree\b|\d%"
_TIME = r"\b\d{1,2}[:.]\d\d\b|\b\d{1,2}\s?(?:am|pm)\b"
_SPAN = (
    r"\b(?:\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|twelve)\b[\w\s-]{0,12}"
    r"\b(?:second|minute|hour|day|week|month|year)s?\b"
)
_DATE = (
    r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)days?\b|\b(?:january|february|march|april|june|july|august"
    r"|september|october|november|december)\b"
)

# The form of a question says what kind of fact answers it.
_HINTS = [
    (
        re.compile(r"\bhow much\b|\bprices?\b|\bcosts?\b|\bfees?\b|\bcharges?\b", re.I),
        re.compile(_MONEY, re.I),
    ),
    (re.compile(r"\bhow (?:long|soon|quick\w*|fast)\b", re.I), re.compile(_SPAN, re.I)),
    (
        re.compile(r"\bwhen\b|\bwhat (?:time|day)\b|\bhours\b", re.I),
        re.compile(f"{_TIME}|{_DATE}|{_SPAN}", re.I),
    ),
    (re.compile(r"\bhow (?:many|old|big|hot|far)\b", re.I), re.compile(r"\d", re.I)),
    (re.compile(r"\b(?:phone|telephone|call)\b", re.I), re.compile(r"\+?\d[\d\s()-]{7,}\d")),
    (re.compile(r"\be-?mail\b", re.I), re.compile(r"\S+@\S+\.\w+")),
]


@dataclass(frozen=True, slots=True)
class Options:
    """Switches for the parts of the search, so the evaluation can measure each one."""

    spelling: bool = True
    synonyms: bool = True
    hints: bool = True
    sections: bool = True


@dataclass(slots=True)
class Term:
    """One idea in the question: the words that can satisfy it, how well, and how telling it is."""

    word: str
    matches: dict[str, float]
    weight: float


@dataclass(slots=True)
class Query:
    terms: list[Term]
    hint: re.Pattern[str] | None = None

    def coverage(self, *groups: tuple[set[str], float], quote: str | None = None) -> float:
        """How much of the question these words account for, from 0 to 1.

        With a quote, the kind of fact asked for counts too: "how much" wants to see an amount.
        """
        total = sum(term.weight for term in self.terms)
        if not total:
            return 0.0
        covered = sum(term.weight * self.best(term, *groups) for term in self.terms)
        if self.hint and quote is not None:
            fact = HINT_WEIGHT * total / len(self.terms)
            total += fact
            covered += fact * bool(self.hint.search(quote))
        return covered / total

    @staticmethod
    def best(term: Term, *groups: tuple[set[str], float]) -> float:
        return max(
            (
                match * worth
                for word, match in term.matches.items()
                for found, worth in groups
                if word in found
            ),
            default=0.0,
        )


@dataclass(slots=True)
class Entry:
    stored: StoredPassage
    body: set[str]
    context: set[str]
    counts: dict[str, float]
    length: float
    sentences: list[set[str]] = field(default_factory=list)  # The search terms of each sentence.


@dataclass(slots=True)
class Hit:
    entry: Entry
    score: float


class Index:
    """All passages in memory. A small business's documents fit easily, and there is no server to run."""

    def __init__(self, passages: Sequence[StoredPassage], options: Options | None = None) -> None:
        self.options = options or Options()
        self.entries: list[Entry] = []
        self.words: set[str] = set(text.STOPWORDS)
        self.postings: dict[str, list[tuple[int, float]]] = {}
        for stored in passages:
            self._add(stored)
        self.average = sum(entry.length for entry in self.entries) / max(1, len(self.entries))

    def _add(self, stored: StoredPassage) -> None:
        sentences = [text.terms(sentence.text) for sentence in stored.passage.sentences]
        body = [term for sentence in sentences for term in sentence]
        title = text.terms(stored.title)
        section = text.terms(stored.passage.section) if self.options.sections else []
        counts: Counter[str] = Counter()
        for found, weight in ((body, 1.0), (section, SECTION_WEIGHT), (title, TITLE_WEIGHT)):
            for term in found:
                counts[term] += weight  # type: ignore[assignment]
        for term, count in counts.items():
            self.postings.setdefault(term, []).append((len(self.entries), count))
        for source in (stored.passage.text, stored.passage.section, stored.title):
            self.words.update(text.words(source))
        self.entries.append(
            Entry(stored, set(body), {*section, *title}, dict(counts), len(body), [set(s) for s in sentences])
        )

    def _rarity(self, term: str) -> float:
        found = len(self.postings.get(term, ()))
        return math.log(1 + (len(self.entries) - found + 0.5) / (found + 0.5))

    def understand(self, question: str) -> Query:
        terms: dict[str, Term] = {}
        for word in text.words(question):
            if word in text.STOPWORDS:
                continue
            matches = {text.stem(word): 1.0}
            if self.options.spelling and word not in self.words and text.stem(word) not in self.postings:
                nearest = text.near(word, self.words)
                if nearest in text.STOPWORDS:
                    continue
                if nearest:
                    matches = {text.stem(nearest): SPELLING_WEIGHT}
            if self.options.synonyms:
                for known, weight in list(matches.items()):
                    for other in text.synonyms().get(known, ()):
                        matches.setdefault(other, weight * SYNONYM_WEIGHT)
            present = sorted(
                (term for term in matches if term in self.postings), key=lambda term: (-matches[term], term)
            )
            # A word that appears nowhere is the most telling one: the documents don't talk about it.
            # Everyday words are the exception.
            weight = max((self._rarity(term) for term in present[:1]), default=self._rarity(""))
            if not present and text.stem(word) in text.common():
                weight *= COMMON_WEIGHT
            terms.setdefault(text.stem(word), Term(word, matches, weight))
        hint = None
        if self.options.hints:
            hint = next((answer for asked, answer in _HINTS if asked.search(question)), None)
        return Query(list(terms.values()), hint)

    def search(self, query: Query, limit: int = 5) -> list[Hit]:
        scores: dict[int, float] = {}
        for term in query.terms:
            best: dict[int, float] = {}
            for word, match in term.matches.items():
                rarity = self._rarity(word)
                for number, count in self.postings.get(word, ()):
                    size = 1 - B + B * self.entries[number].length / (self.average or 1)
                    score = match * rarity * count * (K1 + 1) / (count + K1 * size)
                    best[number] = max(best.get(number, 0.0), score)
            for number, score in best.items():
                scores[number] = scores.get(number, 0.0) + score
        hits = []
        for number, score in scores.items():
            entry = self.entries[number]
            if query.hint and query.hint.search(entry.stored.passage.text):
                score *= HINT_BONUS
            hits.append(Hit(entry, score))
        hits.sort(key=lambda hit: (-hit.score, hit.entry.stored.id))
        return hits[:limit]
