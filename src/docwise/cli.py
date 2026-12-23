"""Command line: `docwise serve` and `docwise add`."""

import argparse
import os
import secrets
import sys
from pathlib import Path

from docwise.config import BadSetting, Settings
from docwise.documents import TYPES, UnreadableDocument, read
from docwise.store import Store


def add(store: Store, paths: list[Path], max_bytes: int) -> int:
    """Add files, or all supported files in a folder. Returns how many could not be added."""
    failed = 0
    files = [
        file
        for path in paths
        for file in (
            sorted(p for p in path.iterdir() if p.suffix.lower() in TYPES) if path.is_dir() else [path]
        )
    ]
    for file in files:
        try:
            if file.stat().st_size > max_bytes:
                raise UnreadableDocument("This file is too large.")
            data = file.read_bytes()
            document = store.add(read(file.name, data), data)
        except (OSError, UnreadableDocument) as problem:
            print(f"  not added  {file.name}: {problem}", file=sys.stderr)
            failed += 1
        else:
            held = f", {document.held} held back for you to check" if document.held else ""
            print(f"  added  {document.name}: {document.passages} passages{held}")
    return failed


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="docwise", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the web app")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--load", type=Path, nargs="+", default=[], help="files or folders to add first")
    load = commands.add_parser("add", help="add documents without the web page")
    load.add_argument("paths", type=Path, nargs="+")
    options = parser.parse_args(arguments)

    try:
        settings = Settings.from_env()
    except BadSetting as problem:
        print(problem, file=sys.stderr)
        return 2
    store = Store(settings.data / "docwise.db")
    if options.command == "add":
        return 1 if add(store, options.paths, settings.max_bytes) else 0

    add(store, options.load, settings.max_bytes)
    if not settings.owner_password:
        password = secrets.token_urlsafe(12)
        os.environ["DOCWISE_OWNER_PASSWORD"] = password
        print(f"\n  Owner's area password for this run: {password}")
        print("  Set DOCWISE_OWNER_PASSWORD to choose your own.\n", flush=True)

    import uvicorn

    uvicorn.run("docwise.app:create_app", factory=True, host=options.host, port=options.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
