"""Read local Git evidence for explicitly configured project roots."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .sensitive import SECRET

MAX_FILES = 20
MAX_COMMITS = 5


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    head: str | None = Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
    branch: str | None = Field(max_length=256)
    staged: int = Field(ge=0)
    unstaged: int = Field(ge=0)
    untracked: int = Field(ge=0)
    conflicts: int = Field(ge=0)


class GitUnavailable(Exception):
    pass


def _git(root: Path, *args: str) -> bytes:
    # Ignore inherited worktree, index, config and Git transport overrides.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_ALLOW_PROTOCOL="",
        GIT_TERMINAL_PROMPT="0",
        LC_ALL="C",
    )
    try:
        return subprocess.run(
            [
                "git",
                "--no-pager",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise GitUnavailable from exc


def _label(raw: bytes) -> str:
    value = raw.decode("utf-8", "replace")
    if SECRET.search(value):
        return "[redacted]"
    return value if len(value) <= 256 else value[:255] + "…"


def is_worktree(root: Path) -> bool:
    # Refuse implicit discovery of an unrelated parent repository.
    marker = root / ".git"
    try:
        if marker.is_symlink() or not (marker.is_dir() or marker.is_file()):
            return False
        top = os.fsdecode(_git(root, "rev-parse", "--show-toplevel").removesuffix(b"\n"))
        return bool(top) and Path(top).resolve() == root
    except (GitUnavailable, OSError, ValueError, RuntimeError):
        return False


def _status(root: Path) -> tuple[Snapshot, list[dict[str, str]], bool]:
    if not is_worktree(root):
        raise GitUnavailable
    data = _git(
        root,
        "status",
        "--porcelain=v2",
        "--branch",
        "-z",
        "--no-renames",
        "--untracked-files=all",
        "--ignore-submodules=all",
    )
    counts = dict(staged=0, unstaged=0, untracked=0, conflicts=0)
    files = []
    total = 0
    headers = {}
    for entry in data.split(b"\0"):
        if not entry:
            continue
        if entry.startswith(b"# "):
            key, _, value = entry[2:].partition(b" ")
            headers[key] = value
            continue
        if entry.startswith(b"? "):
            counts["untracked"] += 1
            status, path = "??", entry[2:]
        elif entry.startswith(b"u "):
            counts["conflicts"] += 1
            status, path = entry[2:4].decode(), entry.split(b" ", 10)[10]
        elif entry.startswith(b"1 "):
            status, path = entry[2:4].decode(), entry.split(b" ", 8)[8]
            counts["staged"] += status[0] != "."
            counts["unstaged"] += status[1] != "."
        else:
            raise GitUnavailable
        total += 1
        if len(files) < MAX_FILES:
            files.append({"status": status, "path": _label(path)})
    oid, branch = headers[b"branch.oid"], headers[b"branch.head"]
    snapshot = Snapshot(
        head=None if oid == b"(initial)" else oid.decode("ascii"),
        branch=None if branch == b"(detached)" else _label(branch),
        **counts,
    )
    return snapshot, files, total > MAX_FILES


def snapshot(root: Path) -> dict[str, Any] | None:
    try:
        return _status(root)[0].model_dump()
    except (GitUnavailable, OSError, ValueError, IndexError, KeyError):
        return None


def compare(root: Path, saved: object) -> dict[str, Any]:
    """The saved SHA is untrusted. Only full Git object IDs may reach the CLI."""
    try:
        current, files, truncated = _status(root)
    except (GitUnavailable, OSError, ValueError, IndexError, KeyError):
        return {"relation": "unavailable"}
    result = {
        "current": current.model_dump(),
        "working_tree": files,
        "working_tree_truncated": truncated,
    }
    if saved is None:
        return dict(result, relation="no_baseline")
    try:
        previous = Snapshot.model_validate(saved)
    except ValidationError:
        return dict(result, relation="invalid_baseline")
    result["saved"] = previous.model_dump()
    result["branch_changed"] = previous.branch != current.branch
    base, head = previous.head, current.head
    if not head or not base:
        return dict(result, relation="unborn" if not head else "no_baseline")
    if base == head:
        return dict(result, relation="same", ahead=0, behind=0)
    try:
        # A shallow checkout or a replaced repository may lack the saved history.
        _git(root, "merge-base", base, head)
        counts = _git(root, "rev-list", "--left-right", "--count", f"{base}...{head}", "--")
        behind, ahead = map(int, counts.split())
        paths = _git(
            root,
            "diff",
            "--name-only",
            "-z",
            "--no-renames",
            "--no-ext-diff",
            "--no-textconv",
            base,
            head,
            "--",
        ).rstrip(b"\0")
        changed = paths.split(b"\0") if paths else []
        commits = []
        if ahead:
            log = _git(
                root,
                "log",
                "--no-show-signature",
                "--no-notes",
                "-z",
                f"-{MAX_COMMITS}",
                "--format=%H%x00%s",
                f"{base}..{head}",
                "--",
            )
            fields = log.removesuffix(b"\0").split(b"\0")
            for oid, subject in zip(fields[::2], fields[1::2], strict=True):
                commits.append({"sha": oid.decode("ascii"), "subject": _label(subject)})
    except (GitUnavailable, ValueError):
        return dict(result, relation="history_unavailable")
    return dict(
        result,
        relation="diverged" if ahead and behind else "ahead" if ahead else "behind",
        ahead=ahead,
        behind=behind,
        commits=commits,
        changed_files=[_label(p) for p in changed[:MAX_FILES]],
        changed_files_count=len(changed),
    )
