"""Cutting a document into passages small enough to search and quote."""

from dataclasses import dataclass, field

from docwise.documents import Parsed
from docwise.screening import talks_to_assistant

WORDS_PER_PASSAGE = 90


@dataclass(slots=True)
class Sentence:
    number: int  # Counted through the whole document, so it can serve as a link target.
    block: int
    text: str
    cells: list[tuple[str, str]] = field(default_factory=list)


@dataclass(slots=True)
class Passage:
    section: str
    page: int | None
    sentences: list[Sentence]
    held: bool = False

    @property
    def text(self) -> str:
        return " ".join(sentence.text for sentence in self.sentences)


def cut(document: Parsed) -> list[Passage]:
    """Passages follow the document: they never cross a heading and never split a paragraph or a row."""
    passages: list[Passage] = []
    path: list[tuple[int, str]] = []
    current: list[Sentence] = []
    page: int | None = None
    size = number = 0

    def close() -> None:
        nonlocal current, size
        if current:
            section = " > ".join(text for _, text in path)
            text = " ".join(sentence.text for sentence in current)
            held = talks_to_assistant(f"{section}\n{text}") or talks_to_assistant(text)
            passages.append(Passage(section, page, current, held))
        current, size = [], 0

    for index, block in enumerate(document.blocks):
        if block.kind == "heading":
            close()
            while path and path[-1][0] >= block.level:
                path.pop()
            if not (block.level <= 1 and block.text.casefold() == document.title.casefold()):
                path.append((block.level, block.text))
            continue
        length = len(block.text.split())
        if current and size + length > WORDS_PER_PASSAGE:
            close()
        if not current:
            page = block.page
        for text in block.sentences():
            number += 1
            current.append(Sentence(number, index, text, block.cells))
        size += length
    close()
    return passages
