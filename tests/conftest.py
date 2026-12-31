from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from memory_bridge.config import Settings
from memory_bridge.index import MemoryIndex


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "00_Inbox").mkdir()
    return Settings(vault=vault, data_dir=tmp_path / "data")


@pytest.fixture
def index(settings: Settings) -> MemoryIndex:
    return MemoryIndex(settings)


def write_note(
    root: Path,
    path: str = "Learning.md",
    text: str = "Testing SQLite and CSV export.",
    extra: str = "",
    identity: str = "learning",
) -> Path:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        f"---\nid: {identity}\ntitle: Learning\ntype: progress\n"
        "created: '2026-10-01'\nupdated: '2026-11-15'\n"
        "tags: [catalog, learning]\nsource: 'user:session-1'\nconfidence: 0.9\n"
        f"status: active\nsensitivity: personal\n{extra}---\n\n# Learning\n\n{text}\n",
        encoding="utf-8",
    )
    return target


def write_project_note(index, path, text, project="Demo", **meta):
    target = index.settings.vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    metadata = yaml.safe_dump({"project": project, **meta}, allow_unicode=True)
    target.write_text(f"---\n{metadata}---\n{text}\n", encoding="utf-8")
    return target
