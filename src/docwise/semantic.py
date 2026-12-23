"""Optional: comparing meanings with a small embedding model that runs on this computer.

Install with `pip install "docwise[semantic]"` and set DOCWISE_SEMANTIC=on. The model (about 70 MB) is
downloaded once. Questions and documents are never sent anywhere.
"""

from __future__ import annotations

import hashlib
import os
from array import array
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Protocol

from docwise.store import Store, StoredPassage

if TYPE_CHECKING:
    import numpy as np

MODEL = "BAAI/bge-small-en-v1.5"


class Embedder(Protocol):
    name: str

    def documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def question(self, text: str) -> list[float]: ...


class LocalEmbedder:
    def __init__(self, cache: str) -> None:
        from fastembed import TextEmbedding

        self.name = MODEL
        self._model: Any = TextEmbedding(MODEL, cache_dir=os.environ.get("FASTEMBED_CACHE_PATH", cache))

    def documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.passage_embed(list(texts))]

    def question(self, text: str) -> list[float]:
        vector: list[float] = next(iter(self._model.query_embed(text))).tolist()
        return vector


class Unit:
    """One paragraph or table row of a passage."""

    __slots__ = ("entry", "start", "stop", "text")

    def __init__(self, entry: int, start: int, stop: int, text: str) -> None:
        self.entry, self.start, self.stop, self.text = entry, start, stop, text


def units(passages: Sequence[StoredPassage]) -> list[Unit]:
    found: list[Unit] = []
    for entry, stored in enumerate(passages):
        sentences = stored.passage.sentences
        start = 0
        for stop in range(1, len(sentences) + 1):
            if stop == len(sentences) or sentences[stop].block != sentences[start].block:
                words = " ".join(sentence.text for sentence in sentences[start:stop])
                place = ". ".join(part for part in (stored.title, stored.passage.section) if part)
                found.append(Unit(entry, start, stop, f"{place}. {words}"))
                start = stop
    return found


class Meanings:
    """Vectors of every unit, kept in the database so that only new text is computed."""

    def __init__(self, store: Store, embedder: Embedder, passages: Sequence[StoredPassage]) -> None:
        import numpy as np

        self.embedder, self.units = embedder, units(passages)
        keys = [hashlib.sha256(f"{embedder.name}\0{unit.text}".encode()).hexdigest() for unit in self.units]
        known = store.vectors(set(keys))
        missing = {key: unit.text for key, unit in zip(keys, self.units, strict=True) if key not in known}
        if missing:
            computed = embedder.documents(list(missing.values()))
            fresh = {key: array("f", vector).tobytes() for key, vector in zip(missing, computed, strict=True)}
            known |= fresh
            store.save_vectors(fresh, keep=set(keys))
        rows = [np.frombuffer(known[key], dtype=np.float32) for key in keys]
        self._matrix: np.ndarray[Any, Any] | None = _unit_length(np.stack(rows)) if rows else None

    def compare(self, question: str) -> list[float]:
        """How close the question is to each unit, from -1 to 1."""
        import numpy as np

        if self._matrix is None:
            return []
        vector = _unit_length(np.asarray([self.embedder.question(question)], dtype=np.float32))
        return [float(value) for value in (self._matrix @ vector[0])]


def _unit_length(matrix: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    import numpy as np

    scaled: np.ndarray[Any, Any] = matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-9)
    return scaled
