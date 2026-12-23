"""Documents, passages and the question log in one SQLite file."""

import hashlib
import json
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from docwise.documents import Block, Parsed
from docwise.passages import Passage, Sentence, cut

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
  digest TEXT NOT NULL, bytes INTEGER NOT NULL, pages INTEGER, blocks TEXT NOT NULL, added REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS passages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  document INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  section TEXT NOT NULL, page INTEGER, sentences TEXT NOT NULL, held INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS passages_by_document ON passages(document);
CREATE TABLE IF NOT EXISTS questions (
  id TEXT PRIMARY KEY, asked REAL NOT NULL, question TEXT NOT NULL, answered INTEGER NOT NULL, helpful INTEGER
);
CREATE INDEX IF NOT EXISTS questions_by_time ON questions(asked);
CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB NOT NULL);
"""


@dataclass(slots=True)
class Document:
    id: int
    name: str
    title: str
    bytes: int
    pages: int | None
    added: float
    passages: int
    held: int


@dataclass(slots=True)
class StoredPassage:
    id: int
    document: int
    name: str
    title: str
    passage: Passage


@dataclass(slots=True)
class LoggedQuestion:
    id: str
    asked: float
    question: str
    answered: bool
    helpful: bool | None


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._open() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)
            db.execute("INSERT OR IGNORE INTO settings VALUES ('secret', ?)", (secrets.token_hex(32),))
            db.execute("INSERT OR IGNORE INTO settings VALUES ('version', '0')")

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                yield db
        finally:
            db.close()

    def _setting(self, name: str) -> str:
        with self._open() as db:
            return str(db.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()[0])

    @property
    def secret(self) -> str:
        return self._setting("secret")

    @property
    def version(self) -> int:
        """Goes up whenever the searchable text changes, so every worker knows to index again."""
        return int(self._setting("version"))

    @staticmethod
    def _changed(db: sqlite3.Connection) -> None:
        db.execute("UPDATE settings SET value = value + 1 WHERE name = 'version'")

    def take_model_call(self, limit: int) -> bool:
        """Count a paid call for today. False once the day's limit is reached."""
        today = time.strftime("%Y-%m-%d", time.gmtime())
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT value FROM settings WHERE name = 'model_calls'").fetchone()
            day, _, count = (row[0] if row else "").partition(" ")
            used = int(count) if day == today else 0
            if used >= limit:
                return False
            db.execute("INSERT OR REPLACE INTO settings VALUES ('model_calls', ?)", (f"{today} {used + 1}",))
        return True

    # Documents

    def add(self, parsed: Parsed, data: bytes) -> Document:
        """Add a document, or put a new version in place of the one with the same name."""
        digest = hashlib.sha256(data).hexdigest()
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT id, digest FROM documents WHERE name = ?", (parsed.name,)).fetchone()
            if old is None or old["digest"] != digest:
                blocks = json.dumps([asdict(block) for block in parsed.blocks], ensure_ascii=False)
                values = (parsed.title, digest, len(data), parsed.pages, blocks, time.time(), parsed.name)
                if old:
                    db.execute("DELETE FROM passages WHERE document = ?", (old["id"],))
                    db.execute(
                        "UPDATE documents SET title=?, digest=?, bytes=?, pages=?, blocks=?, added=? "
                        "WHERE name=?",
                        values,
                    )
                else:
                    db.execute(
                        "INSERT INTO documents (title, digest, bytes, pages, blocks, added, name) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        values,
                    )
                row = db.execute("SELECT id FROM documents WHERE name = ?", (parsed.name,)).fetchone()
                db.executemany(
                    "INSERT INTO passages (document, section, page, sentences, held) VALUES (?, ?, ?, ?, ?)",
                    [
                        (
                            row["id"],
                            p.section,
                            p.page,
                            json.dumps([asdict(s) for s in p.sentences], ensure_ascii=False),
                            p.held,
                        )
                        for p in cut(parsed)
                    ],
                )
                self._changed(db)
        return next(document for document in self.documents() if document.name == parsed.name)

    def documents(self) -> list[Document]:
        with self._open() as db:
            rows = db.execute(
                "SELECT d.id, d.name, d.title, d.bytes, d.pages, d.added, COUNT(p.id) AS passages, "
                "COALESCE(SUM(p.held), 0) AS held FROM documents d LEFT JOIN passages p ON p.document = d.id "
                "GROUP BY d.id ORDER BY d.title COLLATE NOCASE"
            ).fetchall()
        return [Document(**dict(row)) for row in rows]

    def open_document(self, document: int) -> tuple[str, str, list[Block]] | None:
        with self._open() as db:
            row = db.execute("SELECT name, title, blocks FROM documents WHERE id = ?", (document,)).fetchone()
        if row is None:
            return None
        blocks = [
            Block(**{**block, "cells": [(name, value) for name, value in block["cells"]]})
            for block in json.loads(row["blocks"])
        ]
        return row["name"], row["title"], blocks

    def remove(self, document: int) -> bool:
        with self._open() as db:
            removed = db.execute("DELETE FROM documents WHERE id = ?", (document,)).rowcount > 0
            if removed:
                self._changed(db)
        return removed

    # Passages

    def passages(self, *, held: bool = False) -> list[StoredPassage]:
        with self._open() as db:
            rows = db.execute(
                "SELECT p.*, d.name, d.title FROM passages p JOIN documents d ON d.id = p.document "
                "WHERE p.held = ? ORDER BY p.id",
                (held,),
            ).fetchall()
        return [
            StoredPassage(
                row["id"],
                row["document"],
                row["name"],
                row["title"],
                Passage(
                    row["section"],
                    row["page"],
                    [
                        Sentence(s["number"], s["block"], s["text"], [(n, v) for n, v in s["cells"]])
                        for s in json.loads(row["sentences"])
                    ],
                    bool(row["held"]),
                ),
            )
            for row in rows
        ]

    def held_sentences(self, document: int) -> set[int]:
        return {
            sentence.number
            for stored in self.passages(held=True)
            if stored.document == document
            for sentence in stored.passage.sentences
        }

    def release(self, passage: int) -> bool:
        with self._open() as db:
            done = db.execute("UPDATE passages SET held = 0 WHERE id = ? AND held = 1", (passage,)).rowcount
            if done:
                self._changed(db)
        return done > 0

    # Vectors for searching by meaning

    def vectors(self, keys: set[str]) -> dict[str, bytes]:
        with self._open() as db:
            rows = db.execute("SELECT key, vector FROM vectors").fetchall()
        return {row["key"]: row["vector"] for row in rows if row["key"] in keys}

    def save_vectors(self, vectors: dict[str, bytes], keep: set[str]) -> None:
        """Save new vectors and drop those of text that is gone."""
        with self._open() as db:
            old = [(row[0],) for row in db.execute("SELECT key FROM vectors") if row[0] not in keep]
            db.executemany("DELETE FROM vectors WHERE key = ?", old)
            db.executemany("INSERT OR REPLACE INTO vectors VALUES (?, ?)", vectors.items())

    # Questions

    def log(self, question: str, *, answered: bool, keep_days: int) -> str:
        """Remember a question, without anything about who asked it."""
        key = secrets.token_urlsafe(12)
        if keep_days > 0:
            with self._open() as db:
                db.execute("DELETE FROM questions WHERE asked < ?", (time.time() - keep_days * 86400,))
                db.execute(
                    "INSERT INTO questions (id, asked, question, answered) VALUES (?, ?, ?, ?)",
                    (key, time.time(), question, answered),
                )
        return key

    def rate(self, key: str, helpful: bool) -> bool:
        with self._open() as db:
            return db.execute("UPDATE questions SET helpful = ? WHERE id = ?", (helpful, key)).rowcount > 0

    def questions(self, limit: int = 200) -> list[LoggedQuestion]:
        with self._open() as db:
            rows = db.execute("SELECT * FROM questions ORDER BY asked DESC LIMIT ?", (limit,)).fetchall()
        return [
            LoggedQuestion(
                row["id"],
                row["asked"],
                row["question"],
                bool(row["answered"]),
                None if row["helpful"] is None else bool(row["helpful"]),
            )
            for row in rows
        ]

    def forget_questions(self) -> int:
        with self._open() as db:
            return db.execute("DELETE FROM questions").rowcount
