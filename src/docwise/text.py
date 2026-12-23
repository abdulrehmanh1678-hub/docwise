"""Turning text into sentences and search terms."""

import re
import unicodedata
from collections.abc import Iterable
from functools import lru_cache
from importlib import resources

import snowballstemmer

_stemmer = snowballstemmer.stemmer("english")

# Words that say how a question is asked, not what it is about.
STOPWORDS = frozenset(
    [
        "a",
        "about",
        "after",
        "again",
        "all",
        "also",
        "am",
        "an",
        "and",
        "any",
        "anyone",
        "anything",
        "are",
        "aren",
        "as",
        "at",
        "available",
        "be",
        "because",
        "been",
        "before",
        "being",
        "but",
        "by",
        "came",
        "can",
        "cannot",
        "can't",
        "come",
        "comes",
        "could",
        "did",
        "didn",
        "do",
        "does",
        "doesn",
        "doing",
        "don",
        "done",
        "else",
        "ever",
        "every",
        "find",
        "for",
        "from",
        "get",
        "gets",
        "getting",
        "give",
        "given",
        "go",
        "goes",
        "going",
        "got",
        "had",
        "happen",
        "happens",
        "has",
        "have",
        "having",
        "hello",
        "help",
        "her",
        "here",
        "hers",
        "hey",
        "hi",
        "him",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "isn",
        "it",
        "its",
        "just",
        "kind",
        "know",
        "let",
        "like",
        "long",
        "look",
        "looking",
        "lot",
        "make",
        "many",
        "may",
        "me",
        "might",
        "more",
        "most",
        "much",
        "must",
        "my",
        "myself",
        "need",
        "needed",
        "needs",
        "no",
        "not",
        "of",
        "off",
        "ok",
        "okay",
        "on",
        "one",
        "only",
        "or",
        "other",
        "our",
        "ours",
        "out",
        "over",
        "please",
        "possible",
        "really",
        "same",
        "shall",
        "she",
        "should",
        "so",
        "some",
        "somebody",
        "someone",
        "something",
        "still",
        "such",
        "sure",
        "take",
        "takes",
        "tell",
        "than",
        "thank",
        "thanks",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "thing",
        "things",
        "think",
        "this",
        "those",
        "to",
        "too",
        "try",
        "up",
        "us",
        "use",
        "used",
        "using",
        "very",
        "want",
        "wants",
        "was",
        "way",
        "we",
        "well",
        "were",
        "what",
        "when",
        "where",
        "whether",
        "which",
        "while",
        "who",
        "whom",
        "whose",
        "why",
        "will",
        "with",
        "won",
        "would",
        "yes",
        "yet",
        "you",
        "your",
        "yours",
        "yourself",
        "able",
        "allowed",
        "ask",
        "question",
        "wondering",
        "anymore",
        "ahead",
        "actually",
        "exactly",
        "currently",
        "back",
        "u",
        "r",
        "ur",
        "wat",
        "wats",
        "wht",
        "hw",
        "im",
        "ive",
        "id",
        "dont",
        "doesnt",
        "cant",
        "isnt",
        "arent",
        "didnt",
        "whats",
        "wheres",
        "hows",
        "pls",
        "plz",
        "thx",
        "ok",
        "okay",
    ]
)

_WORD = re.compile(r"[a-z0-9]+(?:[.:][0-9]+)*")
_INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\U000e0000-\U000e007f]")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_SENTENCE_END = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[\"'(\[]*[A-Z0-9£$€])")
_ABBREVIATION = re.compile(r"(?:\b(?:e\.g|i\.e|etc|approx|no|mr|mrs|ms|dr|st|vs|inc|ltd)\.|\b[A-Z]\.)$", re.I)


def clean(text: str) -> str:
    """Normalise text and drop characters a reader could not see."""
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    text = text.replace("\f", "\n").replace("\ufb01", "fi").replace("\ufb02", "fl")
    return _CONTROL.sub("", _INVISIBLE.sub("", text))


def squash(text: str) -> str:
    return " ".join(text.split())


def split_sentences(text: str) -> list[str]:
    """Split a paragraph into sentences without breaking on common abbreviations."""
    sentences: list[str] = []
    start = 0
    for match in _SENTENCE_END.finditer(text):
        piece = text[start : match.start()]
        if _ABBREVIATION.search(piece):
            continue
        sentences.append(text[start : match.end()].strip())
        start = match.end()
    if tail := text[start:].strip():
        sentences.append(tail)
    return sentences


def words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    return _WORD.findall(re.sub(r"'s\b|'", "", text))


@lru_cache(maxsize=50_000)
def stem(word: str) -> str:
    return str(_stemmer.stemWord(word))


def terms(text: str) -> list[str]:
    """Search terms of a text: stemmed words without the filler."""
    return [stem(word) for word in words(text) if word not in STOPWORDS]


def near(word: str, vocabulary: Iterable[str]) -> str | None:
    """The closest known word to a misspelt one, or None when nothing is close enough."""
    if len(word) < 5 or word[0].isdigit():
        return None
    limit = 1 if len(word) < 9 else 2
    best: tuple[int, int, str] | None = None
    for candidate in vocabulary:
        if candidate[0] != word[0] or abs(len(candidate) - len(word)) > limit:
            continue
        distance = _edits(word, candidate, limit)
        if distance <= limit and (best is None or (distance, -len(candidate), candidate) < best):
            best = (distance, -len(candidate), candidate)
    return best[2] if best else None


def _edits(a: str, b: str, limit: int) -> int:
    """Edit distance where swapping two neighbouring letters counts as one slip."""
    before: list[int] = []
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            cost = min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, before[j - 2] + 1)
            row.append(cost)
        if min(row) > limit:
            return limit + 1
        before, previous = previous, row
    return previous[-1]


def _listing(name: str) -> list[list[str]]:
    lines = resources.files("docwise").joinpath(name).read_text("utf-8").splitlines()
    return [found for line in lines if (found := line.split("#")[0].split())]


@lru_cache(maxsize=1)
def common() -> frozenset[str]:
    """Stems of everyday words that say little about a subject."""
    return frozenset(stem(word) for line in _listing("common.txt") for word in line)


@lru_cache(maxsize=1)
def synonyms() -> dict[str, frozenset[str]]:
    """Stemmed word to the stemmed words that customers use for the same thing."""
    table: dict[str, set[str]] = {}
    for line in _listing("synonyms.txt"):
        group = {stem(word) for word in line}
        for word in group:
            table.setdefault(word, set()).update(group - {word})
    return {word: frozenset(others) for word, others in table.items()}
