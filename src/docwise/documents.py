"""Reading Markdown, text and PDF files into plain blocks."""

import json
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Literal

from docwise.text import clean, split_sentences, squash

Kind = Literal["heading", "paragraph", "item", "row"]

MAX_PAGES = 300
MAX_CHARACTERS = 2_000_000
PDF_SECONDS = 30
TYPES = {".md": "Markdown", ".markdown": "Markdown", ".txt": "text", ".pdf": "PDF"}


class UnreadableDocument(ValueError):
    """The file cannot be used. The message is written for the person who uploaded it."""


@dataclass(slots=True)
class Block:
    kind: Kind
    text: str
    level: int = 0
    page: int | None = None
    # For a table row: pairs of column name and value.
    cells: list[tuple[str, str]] = field(default_factory=list)

    def sentences(self) -> list[str]:
        if self.kind == "heading":
            return []
        return [self.text] if self.kind == "row" else split_sentences(self.text)


@dataclass(slots=True)
class Parsed:
    name: str
    title: str
    blocks: list[Block]
    pages: int | None = None


def read(name: str, data: bytes) -> Parsed:
    """Check a file and read it. The type has to match the content, not only the name."""
    name = safe_name(name)
    suffix = PurePath(name).suffix.lower()
    if suffix not in TYPES:
        raise UnreadableDocument("Only Markdown (.md), text (.txt) and PDF files can be added.")
    if not data.strip():
        raise UnreadableDocument("This file is empty.")

    if suffix == ".pdf":
        parsed = _read_pdf(name, data)
    else:
        if data.startswith(b"%PDF-"):
            raise UnreadableDocument("This looks like a PDF. Rename it to end in .pdf and try again.")
        try:
            source = clean(data.decode("utf-8-sig")) if b"\x00" not in data else None
        except UnicodeDecodeError:
            source = None
        if source is None:
            raise UnreadableDocument("This file is not plain UTF-8 text.")
        if len(source) > MAX_CHARACTERS:
            raise UnreadableDocument("This file has too much text. Split it into smaller files.")
        blocks = parse_text(source) if suffix == ".txt" else parse_markdown(source)
        parsed = Parsed(name, _title(name, blocks), blocks)

    if not any(block.kind != "heading" for block in parsed.blocks):
        raise UnreadableDocument("No text was found in this file.")
    return parsed


def safe_name(name: str) -> str:
    """Keep the last part of a file name, without anything that could act as a path."""
    name = squash(clean(name).replace("\\", "/")).split("/")[-1].strip(". ")
    if not name:
        raise UnreadableDocument("The file needs a name.")
    stem, suffix = PurePath(name).stem, PurePath(name).suffix
    return stem[: 120 - len(suffix)] + suffix[:12]


def _title(name: str, blocks: list[Block]) -> str:
    first = next((block for block in blocks if block.kind == "heading"), None)
    if first and blocks[0] is first:
        text = first.text
    else:
        text = PurePath(name).stem.replace("-", " ").replace("_", " ")
    return (text[:1].upper() + text[1:].lower() if text.isupper() else text[:1].upper() + text[1:])[:160]


# Markdown

_FENCE = re.compile(r"^\s{0,3}(```+|~~~+)")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_ITEM = re.compile(r"^\s*(?:[-*+•▪◦]|\d{1,3}[.)])\s+(.*)$")
_RULE = re.compile(r"^\s{0,3}(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")


def parse_markdown(source: str) -> list[Block]:
    source = re.sub(r"\A---\n.*?\n---\n", "", source, flags=re.S)
    # Comments don't show to a reader, so they are not part of the document.
    source = re.sub(r"<!--.*?(?:-->|\Z)", "", source, flags=re.S)
    source = re.sub(r"<(script|style)\b.*?(?:</\1\s*>|\Z)", "", source, flags=re.S | re.I)

    blocks: list[Block] = []
    paragraph: list[str] = []
    kind: Kind = "paragraph"

    def flush() -> None:
        nonlocal kind
        if text := _inline(" ".join(paragraph)):
            blocks.append(Block(kind, text))
        paragraph.clear()
        kind = "paragraph"

    lines = source.split("\n")
    i = 0
    while i < len(lines):
        line = re.sub(r"^\s{0,3}(?:>\s?)+", "", lines[i])
        if fence := _FENCE.match(line):
            flush()
            i += 1
            while i < len(lines) and not lines[i].lstrip().startswith(fence[1]):
                if lines[i].strip():
                    blocks.append(Block("paragraph", squash(lines[i])))
                i += 1
        elif heading := _HEADING.match(line):
            flush()
            if text := _inline(heading[2]):
                blocks.append(Block("heading", text, level=len(heading[1])))
        elif "|" in line and i + 1 < len(lines) and "|" in lines[i + 1] and _TABLE_RULE.match(lines[i + 1]):
            flush()
            header = _cells(line)
            i += 2
            while i < len(lines) and "|" in lines[i]:
                if row := make_row(header, _cells(lines[i])):
                    blocks.append(row)
                i += 1
            continue
        elif paragraph and kind == "paragraph" and re.match(r"^\s{0,3}(=+|-+)\s*$", line):
            text = _inline(" ".join(paragraph))
            paragraph.clear()
            blocks.append(Block("heading", text, level=1 if "=" in line else 2))
        elif not line.strip() or _RULE.match(line):
            flush()
        elif item := _ITEM.match(line):
            flush()
            kind = "item"
            paragraph.append(item[1])
        else:
            paragraph.append(line)
        i += 1
    flush()
    return blocks


def make_row(header: list[str], cells: list[str]) -> Block | None:
    pairs = [(name, cells[i] if i < len(cells) else "") for i, name in enumerate(header)]
    text = "; ".join(f"{name}: {value}" if name else value for name, value in pairs if value)
    if not text:
        return None
    return Block("row", text, cells=pairs)


def _cells(line: str) -> list[str]:
    line = line.strip().removeprefix("|")
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    return [_inline(cell.replace("\\|", "|")) for cell in re.split(r"(?<!\\)\|", line)]


def _inline(text: str) -> str:
    """Markdown marks removed, words kept."""
    text = re.sub(r"!\[([^\[\]]*)\]\([^()]*\)", r"\1", text)
    text = re.sub(r"\[([^\[\]]+)\](?:\([^()]*\)|\[[^\[\]]*\])", r"\1", text)
    text = re.sub(r"<((?:https?://|mailto:)[^>\s]+)>", r"\1", text)
    text = re.sub(r"</?[a-zA-Z][^<>]*>", "", text)
    text = re.sub(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", r"\2", text)
    text = re.sub(r"(?<![\w*])\*(?=\S)([^*]+?)(?<=\S)\*(?![\w*])", r"\1", text)
    text = re.sub(r"(?<!\w)_(?=\S)([^_]+?)(?<=\S)_(?!\w)", r"\1", text)
    text = re.sub(r"`+([^`]+)`+", r"\1", text)
    return squash(re.sub(r"\\([\\`*_{}\[\]()#+\-.!|>])", r"\1", text))


# Plain text


def parse_text(source: str) -> list[Block]:
    blocks: list[Block] = []
    for chunk in re.split(r"\n\s*\n", source):
        lines = [squash(line) for line in chunk.split("\n") if line.strip()]
        if not lines:
            continue
        if len(lines) == 2 and re.fullmatch(r"[=\-~*_]{3,}", lines[1]):
            blocks.append(Block("heading", lines[0], level=1 if not blocks else 2))
            continue
        if len(lines[0]) <= 80 and lines[0].isupper() and len(lines[0]) > 3:
            blocks.append(Block("heading", lines.pop(0), level=1 if not blocks else 2))
        blocks += _paragraphs(lines, None)
    return blocks


def _paragraphs(lines: list[str], page: int | None) -> list[Block]:
    blocks: list[Block] = []
    current: list[str] = []
    kind: Kind = "paragraph"
    for line in lines:
        if item := _ITEM.match(line):
            if current:
                blocks.append(Block(kind, _join(current), page=page))
            current, kind = [item[1]], "item"
        else:
            current.append(line)
    if current:
        blocks.append(Block(kind, _join(current), page=page))
    return blocks


def _join(lines: list[str]) -> str:
    """Put wrapped lines back together, along with words that were split by a hyphen."""
    text = lines[0]
    for line in lines[1:]:
        if re.search(r"[a-z]-$", text) and re.match(r"[a-z]", line):
            text = text[:-1] + line
        else:
            text = f"{text} {line}"
    return squash(text)


# PDF


def _read_pdf(name: str, data: bytes) -> Parsed:
    if not data[:1024].lstrip().startswith(b"%PDF-"):
        raise UnreadableDocument("This file is not a PDF.")
    # A crafted PDF can use up time and memory, so a separate process with limits reads it.
    try:
        done = subprocess.run(  # noqa: S603
            [sys.executable, "-I", "-m", "docwise.pdf_worker", str(MAX_PAGES), str(MAX_CHARACTERS)],
            input=data,
            capture_output=True,
            timeout=PDF_SECONDS,
            check=False,
            env={"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8"},
        )
        result = json.loads(done.stdout) if done.returncode == 0 else {"error": "broken"}
    except subprocess.TimeoutExpired:
        result = {"error": "slow"}
    except json.JSONDecodeError:
        result = {"error": "broken"}

    if error := result.get("error"):
        raise UnreadableDocument(
            {
                "locked": "This PDF has a password. Save a copy without one and try again.",
                "long": f"This PDF is too long. The limit is {MAX_PAGES} pages.",
                "slow": "This PDF took too long to read.",
            }.get(error, "This PDF could not be read. It may be damaged.")
        )
    pages = [clean(page) for page in result["pages"]]
    if not any(page.strip() for page in pages):
        raise UnreadableDocument(
            "This PDF has no text in it. It may be a scan, which needs text recognition."
        )
    blocks = parse_pages(pages)
    given = squash(clean(result.get("title") or ""))[:160]
    title = given if given and given.lower() not in {"untitled", "(anonymous)"} else _title(name, blocks)
    if blocks and blocks[0].kind == "heading" and blocks[0].text.casefold() == title.casefold():
        blocks[0].level = 1
    return Parsed(name, title, blocks, pages=len(pages))


def parse_pages(pages: list[str]) -> list[Block]:
    """Rebuild headings and paragraphs from the plain lines of a PDF."""
    split = [[squash(line) for line in page.split("\n")] for page in pages]
    split = _without_running_lines([[line for line in page if line] for page in split])
    widest = max((len(line) for page in split for line in page), default=0)

    blocks: list[Block] = []
    current: list[str] = []
    started = 1

    def flush() -> None:
        if current:
            blocks.extend(_paragraphs(current, started))
            current.clear()

    for number, page in enumerate(split, 1):
        for position, line in enumerate(page):
            following = page[position + 1] if position + 1 < len(page) else ""
            ended = not current or current[-1][-1] in ".!?:"
            if ended and _looks_like_heading(line, following, widest):
                flush()
                blocks.append(Block("heading", line, level=2, page=number))
                continue
            if current and ended and len(current[-1]) < widest * 0.7:
                flush()
            if not current:
                started = number
            current.append(line)
    flush()
    return blocks


def _looks_like_heading(line: str, following: str, widest: int) -> bool:
    return (
        len(line) <= min(70, widest * 0.75)
        and line[-1] not in ".!?:;,"
        and (line[0].isupper() or line[0].isdigit())
        and not _ITEM.match(line)
        and (not following or following[0].isupper() or following[0].isdigit())
        and any(character.isalpha() for character in line)
    )


def _without_running_lines(pages: list[list[str]]) -> list[list[str]]:
    """Drop headers and footers: lines at the edge of a page that repeat on most pages."""
    if len(pages) < 2:
        return pages

    def shape(line: str) -> str:
        return re.sub(r"\d+", "#", line)

    seen = Counter(shape(line) for page in pages for line in {*page[:2], *page[-2:]})
    repeated = {line for line, count in seen.items() if count > len(pages) / 2 and count > 1}
    return [
        [
            line
            for i, line in enumerate(page)
            if not (shape(line) in repeated and (i < 2 or i >= len(page) - 2))
        ]
        for page in pages
    ]
