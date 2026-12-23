"""Save the embedding model's vectors for the sample documents and questions, to reuse in eval/run.py.

python eval/vectors.py vectors.json
"""

import json
import sys
import tempfile
from pathlib import Path

from run import HERE, load

from docwise.semantic import LocalEmbedder, units


def main() -> None:
    embedder = LocalEmbedder()
    asked = [
        json.loads(line)["question"] for line in (HERE / "questions.jsonl").read_text("utf-8").splitlines()
    ]
    with tempfile.TemporaryDirectory() as folder:
        texts = [unit.text for unit in units(load(Path(folder)).passages())]
    vectors = {
        "model": embedder.name,
        "documents": dict(zip(texts, embedder.documents(texts), strict=True)),
        "questions": {question: embedder.question(question) for question in asked},
    }
    Path(sys.argv[1]).write_text(json.dumps(vectors), "utf-8")
    print(f"{len(texts)} texts and {len(asked)} questions")


if __name__ == "__main__":
    main()
