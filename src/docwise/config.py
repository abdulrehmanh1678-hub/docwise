"""Settings, all read from environment variables."""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path


class BadSetting(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Settings:
    data: Path = Path("data")
    owner_password: str = field(default="", repr=False)
    business: str = "Docwise"
    contact: str = ""
    starters: tuple[str, ...] = ()
    embed_origins: tuple[str, ...] = ()
    max_bytes: int = 10 * 1024 * 1024
    max_documents: int = 200
    keep_questions_days: int = 30
    questions_per_minute: int = 20
    semantic: bool = False
    writer: str = ""
    model: str = ""
    model_calls_per_day: int = 300

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env

        def get(name: str, default: str = "") -> str:
            return env.get(f"DOCWISE_{name}", default).strip()

        def number(name: str, default: int, low: int, high: int) -> int:
            raw = get(name, str(default))
            if not raw.isdigit() or not low <= int(raw) <= high:
                raise BadSetting(f"DOCWISE_{name} has to be a whole number from {low} to {high}.")
            return int(raw)

        password = get("OWNER_PASSWORD")
        if password and len(password) < 12:
            raise BadSetting("DOCWISE_OWNER_PASSWORD needs at least 12 characters.")
        origins = tuple(get("EMBED_ORIGINS").split())
        for origin in origins:
            # These go into a security header, so only plain origins are accepted.
            if not re.fullmatch(r"https?://[A-Za-z0-9.-]+(?::\d{1,5})?", origin):
                raise BadSetting(f"DOCWISE_EMBED_ORIGINS: {origin!r} is not like https://www.example.com")
        writer = get("WRITER").lower()
        if writer not in {"", "none", "anthropic"}:
            raise BadSetting("DOCWISE_WRITER can be 'anthropic' or left out.")
        writer = "" if writer == "none" else writer
        if writer and not get("MODEL"):
            raise BadSetting("Set DOCWISE_MODEL to the model that should write the answers.")
        return cls(
            data=Path(get("DATA", "data")),
            owner_password=password,
            business=get("BUSINESS", "Docwise")[:80] or "Docwise",
            contact=get("CONTACT")[:200],
            starters=tuple(part.strip()[:120] for part in get("STARTERS").split("|") if part.strip())[:4],
            embed_origins=origins,
            max_bytes=number("MAX_MB", 10, 1, 50) * 1024 * 1024,
            max_documents=number("MAX_DOCUMENTS", 200, 1, 5000),
            keep_questions_days=number("KEEP_QUESTIONS_DAYS", 30, 0, 3650),
            questions_per_minute=number("QUESTIONS_PER_MINUTE", 20, 1, 1000),
            semantic=get("SEMANTIC").lower() in {"1", "on", "true", "yes"},
            writer=writer,
            model=get("MODEL"),
            model_calls_per_day=number("MODEL_CALLS_PER_DAY", 300, 0, 1_000_000),
        )
