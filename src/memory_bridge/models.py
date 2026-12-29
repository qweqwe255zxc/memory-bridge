from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from pydantic import BaseModel, Field


def project_key(name: str) -> str:
    return unicodedata.normalize("NFKC", name).strip().casefold()


def updated_at(metadata: dict[str, Any]) -> datetime:
    """Compare ISO timestamps as instants. Treat naive dates as UTC and invalid dates as oldest."""
    value = metadata.get("updated", metadata.get("created"))
    try:
        stamp = datetime.fromisoformat(str(value))
        return stamp.astimezone(UTC) if stamp.tzinfo else stamp.replace(tzinfo=UTC)
    except (ValueError, OverflowError):
        return datetime.min.replace(tzinfo=UTC)


def is_archived(metadata: dict[str, Any]) -> bool:
    return str(metadata.get("status", "")).casefold() in ("archived", "outdated")


@dataclass(frozen=True)
class Chunk:
    heading: str
    text: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class Note:
    path: str
    title: str
    text: str
    digest: str
    tags: tuple[str, ...]
    aliases: tuple[str, ...]
    links: tuple[str, ...]
    chunks: tuple[Chunk, ...]
    note_id: str
    metadata: dict[str, Any]
    body_start_line: int = 1

    @property
    def citation(self) -> str:
        """One-based physical file lines, including any frontmatter in the count."""
        if not self.text:
            return f"{self.path}:L1"
        end = self.body_start_line + len(self.text.splitlines()) - 1
        return f"{self.path}:L{self.body_start_line}-L{end}"


class SearchFilters(BaseModel):
    model_config = {"extra": "forbid"}
    tags: list[str] = Field(default_factory=list, max_length=30)
    category: str | None = Field(default=None, max_length=200)
    project: str | None = Field(default=None, max_length=200)
    source: str | None = Field(default=None, max_length=200)
    updated_after: date | None = None
    updated_before: date | None = None
    include_archived: bool = False


class Hit(BaseModel):
    note_id: str
    path: str
    title: str
    heading: str
    text: str
    start_line: int
    end_line: int
    score: float
    citation: str
    obsidian_uri: str
    tags: list[str]
    metadata: dict[str, Any] = Field(default_factory=dict)


class SearchResult(BaseModel):
    query: str
    mode: str
    hits: list[Hit] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class SyncReport(BaseModel):
    indexed: int = 0
    unchanged: int = 0
    removed: int = 0
    excluded: int = 0
    chunks: int = 0
    warnings: list[str] = Field(default_factory=list)
    skipped_paths: set[str] = Field(default_factory=set, exclude=True)

    def project_warnings(self, project_id: str) -> list[str]:
        if any(path.startswith(f"02_Projects/{project_id}/") for path in self.skipped_paths):
            return [
                "Some project notes were skipped. The latest session may be missing. "
                "Run memory doctor."
            ]
        return []


class ContextResult(BaseModel):
    markdown: str
    sources: list[Hit]
    warnings: list[str]
    characters: int
