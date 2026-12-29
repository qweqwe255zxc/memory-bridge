from __future__ import annotations

import difflib
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import yaml
from filelock import FileLock
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .backup import Backups
from .git_bindings import registration_offer
from .index import MemoryIndex
from .vault import VaultError


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str | None = Field(default=None, min_length=1, max_length=100_000)
    append: str | None = Field(default=None, min_length=1, max_length=100_000)
    title: str | None = Field(default=None, min_length=1, max_length=200, pattern=r"^[^\r\n]+$")
    tags: list[str] | None = Field(default=None, max_length=30)
    status: str | None = Field(default=None, pattern="^(active|completed|outdated|archived)$")
    confidence: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def check(self) -> Changes:
        if not self.model_dump(exclude_none=True):
            raise ValueError("At least one change is required")
        if self.text is not None and self.append is not None:
            raise ValueError("Choose either text replacement or append")
        if self.tags is not None:
            import re

            if any(not re.fullmatch(r"[\w/-]{1,80}", tag) for tag in self.tags):
                raise ValueError("Invalid tag")
        return self


STATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS proposals(
    id TEXT PRIMARY KEY, status TEXT NOT NULL, created TEXT NOT NULL,
    payload TEXT NOT NULL, path TEXT, before_hash TEXT, after_hash TEXT
);
CREATE TABLE IF NOT EXISTS history(
    id INTEGER PRIMARY KEY, proposal_id TEXT NOT NULL, created TEXT NOT NULL,
    action TEXT NOT NULL, details TEXT NOT NULL,
    before_content TEXT, after_content TEXT
);
"""


class Proposals:
    """Durable application state, separate from the rebuildable search index."""

    def __init__(self, index: MemoryIndex):
        self.index = index
        self.path = index.data / "state.sqlite3"
        if self.path.is_symlink():
            raise ValueError("State database must not be a symlink")
        self.lock = FileLock(index.data / "state.lock", timeout=60, mode=0o600)
        with self.lock, self.connect() as db:
            db.executescript(STATE_SCHEMA)
        self.path.chmod(0o600)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")
        try:
            with db:
                yield db
        finally:
            db.close()

    def propose(
        self,
        text: str,
        source: str,
        title: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        if not text.strip() or len(text.encode()) > self.index.settings.max_note_bytes // 2:
            raise ValueError("text is empty or too large")
        if not source.strip() or len(source) > 500:
            raise ValueError("Provide a source containing 1–500 characters")
        title = title or text.strip().splitlines()[0][:100]
        changes = Changes(title=title, tags=tags or [], text=text)
        candidates = self.index.search(text[:1000], limit=5).hits
        payload = {
            "kind": "create",
            "text": text,
            "title": changes.title,
            "tags": changes.tags,
            "source": source,
            "confidence": 0.5,
            "review": "unverified; human review required",
            "candidates": [c.model_dump() for c in candidates],
            "possible_conflict": bool(candidates),
            "possible_duplicate": any(
                text.strip().casefold() in c.text.casefold() for c in candidates
            ),
        }
        return self._save(payload)

    def update(self, note_id: str, changes: Changes, source: str) -> dict[str, Any]:
        if not source.strip() or len(source) > 500:
            raise ValueError("A source containing 1–500 characters is required")
        note = self.index.get(note_id)
        payload = {
            "kind": "update",
            "note_id": note["note_id"],
            "source": source,
            "changes": changes.model_dump(exclude_none=True),
            "review": "human review required",
            "possible_conflict": True,
        }
        return self._save(payload, note["path"], note["digest"])

    def _save(self, payload: dict[str, Any], path=None, before_hash=None) -> dict[str, Any]:
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self.lock, self.connect() as db:
            # Repeated tool calls are idempotent while a matching proposal is pending.
            existing = db.execute(
                "SELECT id FROM proposals WHERE status='pending' AND payload=? "
                "AND before_hash IS ?",
                (encoded, before_hash),
            ).fetchone()
            if existing:
                identity = existing[0]
            else:
                identity = str(uuid.uuid4())
                now = datetime.now(UTC).isoformat()
                db.execute(
                    "INSERT INTO proposals VALUES(?,?,?,?,?,?,NULL)",
                    (
                        identity,
                        "pending",
                        now,
                        encoded,
                        path,
                        before_hash,
                    ),
                )
                db.execute(
                    "INSERT INTO history(proposal_id,created,action,details) VALUES(?,?,?,?)",
                    (identity, now, "proposed", encoded),
                )
        return self.get(identity)

    def get(self, identity: str) -> dict[str, Any]:
        with self.connect() as db:
            row = db.execute("SELECT * FROM proposals WHERE id=?", (identity,)).fetchone()
        if row is None:
            raise ValueError("Proposal not found")
        return {**dict(row), "payload": json.loads(row["payload"])}

    def list(self, status: str = "pending") -> list[dict[str, Any]]:
        if status not in ("pending", "applying", "applied", "rejected", "all"):
            raise ValueError("Invalid proposal status")
        with self.connect() as db:
            rows = db.execute(
                "SELECT id FROM proposals WHERE status=? OR ?='all' ORDER BY created DESC",
                (status, status),
            ).fetchall()
        return [self.get(row[0]) for row in rows]

    def conflicts(self) -> list[dict[str, Any]]:
        output = []
        for proposal in self.list():
            payload = proposal["payload"]
            if not payload.get("possible_conflict"):
                continue
            paths = [c["path"] for c in payload.get("candidates", [])]
            if proposal["path"]:
                paths.append(proposal["path"])
            try:
                for path in paths:
                    self.index.vault.read(path)
            except VaultError:
                # Saved candidates may contain older text; don't expose a proposal referring
                # to sources that have since become private, excluded or unavailable.
                continue
            output.append(proposal)
        return output

    def _render(self, proposal: dict[str, Any]) -> tuple[str, str, str | None]:
        payload = proposal["payload"]
        now = datetime.now(UTC).isoformat()
        before = None
        if payload["kind"] == "create":
            path = payload.get("relative_path", f"00_Inbox/{proposal['id']}.md")
            metadata = {
                "id": proposal["id"],
                "type": "memory",
                "title": payload["title"],
                "created": now,
                "updated": now,
                "tags": payload["tags"],
                "source": payload["source"],
                "confidence": payload["confidence"],
                "status": "active",
                "sensitivity": "personal",
            }
            metadata.update(payload.get("metadata", {}))
            body = f"# {payload['title']}\n\n{payload['text'].rstrip()}\n"
        else:
            path = proposal["path"]
            note = self.index.vault.read(path)
            if note.digest != proposal["before_hash"]:
                raise VaultError("Note changed since proposal; create a new proposal")
            before = self.index.vault._read(path).decode("utf-8-sig")
            metadata = dict(note.metadata)
            changes = payload["changes"]
            body = changes.get("text", note.text)
            if "append" in changes:
                body = body.rstrip() + f"\n\n## Update {now[:10]}\n\n" + changes["append"] + "\n"
            metadata.update({k: v for k, v in changes.items() if k not in ("text", "append")})
            metadata.setdefault("id", note.note_id)
            metadata.setdefault("type", "memory")
            metadata.setdefault("created", now)
            metadata.setdefault("confidence", 0.5)
            metadata.setdefault("status", "active")
            metadata.setdefault("sensitivity", "personal")
            metadata.setdefault("tags", [])
            metadata["updated"] = now
            metadata["source"] = payload["source"]
        content = "---\n" + yaml.safe_dump(metadata, allow_unicode=True, sort_keys=False)
        content += "---\n\n" + body.lstrip("\n")
        if len(content.encode()) > self.index.settings.max_note_bytes:
            raise VaultError("Updated note exceeds max_note_bytes")
        return path, content, before

    def preview(self, identity: str) -> dict[str, Any]:
        proposal = self.get(identity)
        path, content, before = self._render(proposal)
        return {
            "proposal": proposal,
            "path": path,
            "diff": "".join(
                difflib.unified_diff(
                    (before or "").splitlines(keepends=True),
                    content.splitlines(keepends=True),
                    fromfile=path + " (before)",
                    tofile=path + " (proposed)",
                )
            ),
        }

    def approve(self, identity: str) -> dict[str, Any]:
        result = self._apply(identity)
        payload = result["payload"]
        if payload.get("registration_paths"):
            result.update(
                registration_offer(
                    self.index.settings,
                    payload["metadata"]["project"],
                    payload["registration_paths"],
                )
            )
        return result

    def _apply(self, identity: str) -> dict[str, Any]:
        # Deliberately exposed only to the local CLI, never to an AI tool or HTTP endpoint.
        with self.lock:
            proposal = self.get(identity)
            if proposal["status"] == "applied":
                return proposal
            if proposal["status"] == "applying":
                return self._recover(proposal)
            if proposal["status"] != "pending":
                raise ValueError("Only pending proposals can be approved")
            path, content, before = self._render(proposal)
            backup = Backups(self.index.settings).create()
            after_hash = hashlib.sha256(content.encode()).hexdigest()
            now = datetime.now(UTC).isoformat()
            with self.connect() as db:
                db.execute(
                    "UPDATE proposals SET status='applying',path=?,after_hash=? WHERE id=?",
                    (path, after_hash, identity),
                )
                db.execute(
                    "INSERT INTO history(proposal_id,created,action,details,before_content,"
                    "after_content) VALUES(?,?,?,?,?,?)",
                    (
                        identity,
                        now,
                        "prepared",
                        json.dumps({"backup": str(backup), "path": path}),
                        before,
                        content,
                    ),
                )
            if proposal["payload"]["kind"] == "create":
                self.index.vault.ensure_parent(path)
            self.index.vault.write_atomic(path, content, proposal["before_hash"])
            self._mark_applied(identity)
            self.index.sync()
            return self.get(identity)

    def _mark_applied(self, identity: str) -> None:
        with self.connect() as db:
            db.execute("UPDATE proposals SET status='applied' WHERE id=?", (identity,))
            db.execute(
                "INSERT INTO history(proposal_id,created,action,details) VALUES(?,?,?,?)",
                (
                    identity,
                    datetime.now(UTC).isoformat(),
                    "applied",
                    "{}",
                ),
            )

    def _recover(self, proposal: dict[str, Any]) -> dict[str, Any]:
        try:
            digest = self.index.vault.read(proposal["path"]).digest
        except VaultError:
            digest = None
        if digest == proposal["after_hash"]:
            self._mark_applied(proposal["id"])
            self.index.sync()
            return self.get(proposal["id"])
        if digest == proposal["before_hash"]:
            # A prepared write never reached disk; preserve its exact content on retry.
            with self.connect() as db:
                row = db.execute(
                    "SELECT after_content FROM history WHERE proposal_id=? AND action='prepared' "
                    "ORDER BY id DESC LIMIT 1",
                    (proposal["id"],),
                ).fetchone()
            if proposal["payload"]["kind"] == "create":
                self.index.vault.ensure_parent(proposal["path"])
            self.index.vault.write_atomic(proposal["path"], row[0], proposal["before_hash"])
            self._mark_applied(proposal["id"])
            self.index.sync()
            return self.get(proposal["id"])
        raise VaultError("Interrupted proposal conflicts with current file; inspect history")

    def reject(self, identity: str) -> dict[str, Any]:
        with self.lock, self.connect() as db:
            row = db.execute("SELECT status FROM proposals WHERE id=?", (identity,)).fetchone()
            if row is None or row[0] != "pending":
                raise ValueError("Only pending proposals can be rejected")
            db.execute("UPDATE proposals SET status='rejected' WHERE id=?", (identity,))
            db.execute(
                "INSERT INTO history(proposal_id,created,action,details) VALUES(?,?,?,?)",
                (
                    identity,
                    datetime.now(UTC).isoformat(),
                    "rejected",
                    "{}",
                ),
            )
        return self.get(identity)

    def history(self, identity: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM history WHERE proposal_id=? OR ? IS NULL ORDER BY id",
                (identity, identity),
            ).fetchall()
        return [dict(row) for row in rows]

    def log_export(self, path: str, before: str | None, after: str, backup: str) -> None:
        with self.lock, self.connect() as db:
            db.execute(
                "INSERT INTO history(proposal_id,created,action,details,before_content,"
                "after_content) VALUES(?,?,?,?,?,?)",
                (
                    "context-export",
                    datetime.now(UTC).isoformat(),
                    "context-export",
                    json.dumps({"path": path, "backup": backup}),
                    before,
                    after,
                ),
            )
