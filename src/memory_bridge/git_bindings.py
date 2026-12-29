"""Local opt-in for project Git worktrees. Never take permissions from a vault note."""

from __future__ import annotations

import json
import sqlite3
import sys
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from .config import Settings
from .git_context import is_worktree
from .models import project_key


def _path(settings: Settings) -> Path:
    assert settings.data_dir is not None
    return settings.data_dir / "git-bindings.sqlite3"


@contextmanager
def _store(settings: Settings):
    # Keep machine-local permissions out of vault backups and the rebuildable index.
    path = _path(settings)
    if path.is_symlink():
        raise ValueError("Git bindings must not be a symlink")
    db = sqlite3.connect(path)
    try:
        path.chmod(0o600)
        db.row_factory = sqlite3.Row
        with db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS bindings ("
                "project TEXT PRIMARY KEY, root TEXT NOT NULL, offer TEXT UNIQUE, enabled INTEGER)"
            )
            yield db
    finally:
        db.close()


def _binding(db: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    # v0.3.0 stored casefolded names without Unicode normalization. Never choose
    # a repository automatically if two previous decisions now share one key.
    db.row_factory = sqlite3.Row
    db.create_function("project_key", 1, project_key)
    rows = db.execute("SELECT * FROM bindings WHERE project_key(project)=?", (name,)).fetchall()
    if len(rows) > 1:
        raise ValueError("Ambiguous Git bindings. Reset the choice with git-forget.")
    return rows[0] if rows else None


def repository(
    settings: Settings, project: str, *, warnings: list[str] | None = None
) -> Path | None:
    name = project_key(project)
    configured = settings.git_repositories.get(name)
    path = _path(settings)
    if configured or not path.exists():
        return configured
    try:
        if path.is_symlink():
            raise ValueError("Git bindings must not be a symlink")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            row = _binding(db, name)
        return Path(row["root"]) if row and row["enabled"] else None
    except (OSError, sqlite3.Error, ValueError):
        if warnings is not None:
            warnings.append("Local Git settings unavailable. Skipping Git.")
        return None


def registration_offer(settings: Settings, project: str, paths: list[str]) -> dict:
    """Only call after a successful registration, using its explicit workspace paths."""
    name = project_key(project)
    if name in settings.git_repositories or not paths:
        return {}
    try:
        roots = set()
        for value in paths:
            path = Path(value)
            if path.is_absolute() and not path.is_symlink():
                root = path.resolve()
                if is_worktree(root):
                    roots.add(root)
        if not roots:
            return {}
        if len(roots) != 1:
            return {"warnings": ["Multiple Git worktrees found. Choose one in git_repositories."]}
        root = str(roots.pop())
        with _store(settings) as db:
            db.execute("BEGIN IMMEDIATE")
            row = _binding(db, name)
            if row is None:
                row = db.execute(
                    "INSERT INTO bindings(project,root,offer) VALUES(?,?,?) RETURNING *",
                    (name, root, uuid.uuid4().hex),
                ).fetchone()
            if row["root"] != root:
                return {"warnings": ["Different Git workspace on record. Binding unchanged."]}
            if row["enabled"] is not None:
                return {}
    except (OSError, RuntimeError, sqlite3.Error, ValueError):
        return {"warnings": ["Could not check the Git integration. Registration was saved."]}

    label = json.dumps(project, ensure_ascii=False)
    directory = json.dumps(root, ensure_ascii=False)
    if settings.language == "ru":
        question = (
            f"Для проекта {label} найден Git в {directory}. Включить интеграцию? "
            "В итогах сохранятся коммит, ветка и счётчики изменений. При продолжении "
            "клиент увидит пути файлов и заголовки коммитов."
        )
    else:
        question = (
            f"Found Git for {label} in {directory}. Enable integration? "
            "Sessions will store the commit, branch and change counts. On resume the client "
            "can see file paths and commit subjects."
        )
    return {"git_offer": {"id": row["offer"], "question": question, "root": root}}


def decide(settings: Settings, offer_id: str, enable: bool) -> dict:
    """Only an outstanding offer can authorize the exact detected repository."""
    if type(enable) is not bool or not _path(settings).exists():
        raise ValueError("Expected a pending Git offer and a boolean answer")
    with _store(settings) as db:
        row = db.execute(
            "SELECT * FROM bindings WHERE offer=? AND enabled IS NULL", (offer_id,)
        ).fetchone()
        if not row or project_key(row["project"]) in settings.git_repositories:
            raise ValueError("Git offer is invalid, already answered or overridden by config")
        _binding(db, project_key(row["project"]))
        if enable and not is_worktree(Path(row["root"])):
            raise ValueError("Git worktree is no longer available")
        changed = db.execute(
            "UPDATE bindings SET enabled=?, offer=NULL WHERE offer=? AND enabled IS NULL",
            (enable, offer_id),
        )
        if not changed.rowcount:
            raise ValueError("Git offer already answered")
    return {"git_enabled": enable}


def forget(settings: Settings, project: str) -> dict:
    name = project_key(project)
    if name in settings.git_repositories:
        raise ValueError("Remove this project's git_repositories entry from the config instead")
    if _path(settings).exists():
        with _store(settings) as db:
            db.create_function("project_key", 1, project_key)
            db.execute("DELETE FROM bindings WHERE project_key(project)=?", (name,))
    return {"project": project, "git_enabled": False}


def answer_offer(settings: Settings, result: dict, enable: bool) -> dict:
    # Registration is already durable when the user answers. Preserve the receipt
    # even if the repository disappeared or a second client answered first.
    offer = result.pop("git_offer")
    try:
        result.update(decide(settings, offer["id"], enable))
    except (ValueError, sqlite3.Error, OSError):
        result.setdefault("warnings", []).append("Registration saved. Git choice not applied.")
    return result


def prompt(settings: Settings, result: dict) -> dict:
    """Keep stdout valid JSON and never consume piped input as consent."""
    offer = result.get("git_offer")
    if not offer or not sys.stdin.isatty():
        return result
    ru = settings.language == "ru"
    while True:
        print(offer["question"], "[д/Н]" if ru else "[y/N]", file=sys.stderr, flush=True)
        try:
            answer = input().strip().casefold()
        except (EOFError, KeyboardInterrupt):
            return result
        if answer in {"yes", "y", "да", "д", "no", "n", "нет", "н", ""}:
            return answer_offer(settings, result, answer in {"yes", "y", "да", "д"})
