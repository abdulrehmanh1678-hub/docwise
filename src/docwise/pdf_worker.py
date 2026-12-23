"""Reads one PDF from standard input in a process of its own and prints its text as JSON."""

import io
import json
import sys


def limit(seconds: int, megabytes: int) -> None:
    try:
        import resource
    except ImportError:  # Windows has no such limits, and the caller's timeout still holds.
        return
    size = megabytes * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
    resource.setrlimit(resource.RLIMIT_AS, (size, size))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))


def extract(data: bytes, max_pages: int, max_characters: int) -> dict[str, object]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        return {"error": "locked"}
    if len(reader.pages) > max_pages:
        return {"error": "long"}
    pages: list[str] = []
    total = 0
    for page in reader.pages:
        pages.append(page.extract_text())
        total += len(pages[-1])
        if total > max_characters:
            return {"error": "long"}
    title = reader.metadata.title if reader.metadata else None
    return {"pages": pages, "title": title}


def main() -> None:
    data = sys.stdin.buffer.read()
    limit(seconds=25, megabytes=768)
    try:
        result = extract(data, int(sys.argv[1]), int(sys.argv[2]))
    except Exception:  # Any failure here means the same thing to the person: the file is unusable.
        result = {"error": "broken"}
    sys.stdout.write(json.dumps(result))


if __name__ == "__main__":
    main()
