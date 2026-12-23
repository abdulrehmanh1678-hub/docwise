"""Record the embedding model's vectors for the sample documents and questions in eval/vectors.json.

With the recording, eval/run.py can measure the search by meaning without downloading the model.
Needs the "semantic" extra. Run it again after changing the sample documents or the questions.
"""

import base64
import json
import tempfile
from array import array
from collections.abc import Sequence
from pathlib import Path

FILE = Path(__file__).parent / "vectors.json"


class Recorded:
    """Stands in for the embedding model and answers from the recording."""

    def __init__(self) -> None:
        saved = json.loads(FILE.read_text("utf-8"))
        self.name: str = saved["model"]
        self._vectors: dict[str, dict[str, str]] = saved["vectors"]

    def documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._read("documents", text) for text in texts]

    def question(self, text: str) -> list[float]:
        return self._read("questions", text)

    def _read(self, group: str, text: str) -> list[float]:
        try:
            return array("f", base64.b64decode(self._vectors[group][text])).tolist()
        except KeyError:
            raise SystemExit(f"Not in the recording: {text!r}. Run python eval/vectors.py again.") from None


def main() -> None:
    from run import HERE, load

    from docwise.semantic import LocalEmbedder, units

    embedder = LocalEmbedder(str(HERE / ".models"))
    lines = (HERE / "questions.jsonl").read_text("utf-8").splitlines()
    asked = [json.loads(line)["question"] for line in lines]
    with tempfile.TemporaryDirectory() as folder:
        texts = [unit.text for unit in units(load(Path(folder)).passages())]

    def pack(vector: list[float]) -> str:
        return base64.b64encode(array("f", vector).tobytes()).decode()

    vectors = {
        "documents": dict(zip(texts, map(pack, embedder.documents(texts)), strict=True)),
        "questions": {question: pack(embedder.question(question)) for question in asked},
    }
    FILE.write_text(
        json.dumps({"model": embedder.name, "vectors": vectors}, indent=0, ensure_ascii=False), "utf-8"
    )
    print(f"{len(texts)} texts and {len(asked)} questions")


if __name__ == "__main__":
    main()
