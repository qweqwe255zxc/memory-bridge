from __future__ import annotations

import hashlib
import unicodedata
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import PurePosixPath

from .backup import Backups
from .graph import HUB_KINDS, MAX_SHARED, LinkTargets, missing_paths, note_terms, project_nodes
from .index import MemoryIndex
from .models import Note, is_archived, project_key
from .proposals import Proposals
from .vault import VaultError


def _graph_report(notes: list[Note], attachments: set[str], warnings: list[str]) -> dict:
    # Use the same live scan as doctor. Refreshing SQLite here would hide index drift.
    targets = LinkTargets()
    for path in attachments:
        targets.paths[project_key(path)].add(path)
        targets.names[project_key(PurePosixPath(path).name)].add(path)
    active = set()
    bodies = defaultdict(list)
    nodes = project_nodes((n.path, n.title, n.digest, n.metadata) for n in notes)
    roots = {}
    for note in notes:
        targets.add(note.path, note.title)
        for alias in note.aliases:
            targets.names[project_key(alias)].add(note.path)
        if is_archived(note.metadata):
            continue
        active.add(note.path)
        # Compare bodies independently of YAML IDs, timestamps and line endings.
        body = unicodedata.normalize("NFC", "\n".join(note.text.splitlines()).strip())
        if body:
            bodies[hashlib.sha256(body.encode()).digest()].append(note.path)
        node = nodes.get(note.path)
        if node and (node.owner not in roots or node.resume_order > roots[node.owner].resume_order):
            roots[node.owner] = node

    connected = set()
    shared = defaultdict(set)
    ambiguous = []
    for note in notes:
        node = nodes.get(note.path)
        if node and node.kind in HUB_KINDS and roots[node.owner] != node:
            connected.update((note.path, roots[node.owner].path))
        seen = set()
        for kind, value in note_terms(note):
            if kind != "link":
                if node and kind != "alias" and value and len(value) <= 512:
                    shared[node.owner, kind, value].add(note.path)
                continue
            target = project_key(value.partition("#")[0])
            if not target or target in seen:
                continue
            seen.add(target)
            options = targets.resolve(note.path, target)
            if not options:
                warnings.append(f"Unresolved wikilink in {note.path}: [[{value}]]")
            elif len(options) > 1:
                if note.path in active:
                    ambiguous.append(
                        {"source": note.path, "link": value, "candidates": sorted(options)}
                    )
            else:
                other = next(iter(options))
                if note.path in active and other in active and other != note.path:
                    connected.update((note.path, other))
    for members in shared.values():
        if 1 < len(members) <= MAX_SHARED:
            connected.update(members)
    isolated = sorted(active - connected)
    duplicates = sorted(sorted(group) for group in bodies.values() if len(group) > 1)
    if isolated:
        warnings.append(f"{len(isolated)} isolated notes. See graph.isolated.")
    if ambiguous:
        warnings.append(f"{len(ambiguous)} ambiguous wikilinks. See graph.ambiguous.")
    if duplicates:
        warnings.append(f"{len(duplicates)} groups of duplicate note bodies. See graph.duplicates.")
    return {"isolated": isolated, "ambiguous": ambiguous, "duplicates": duplicates}


def doctor(index: MemoryIndex) -> dict[str, object]:
    errors: list[str] = []
    warnings: list[str] = []
    notes = []
    attachments = set()
    excluded = 0
    try:
        paths = index.vault.paths(include_attachments=True)
        for path in paths:
            file = PurePosixPath(path)
            if file.suffix.lower() != ".md":
                attachments.add(path)
                continue
            try:
                notes.append(index.vault.read(path))
            except VaultError as exc:
                if str(exc) in (
                    "Note is private",
                    "Note is excluded by frontmatter",
                    "Note is excluded by sensitivity",
                ):
                    excluded += 1
                else:
                    errors.append(f"{path}: {exc}")
    except VaultError as exc:
        errors.append(str(exc))
    identities: dict[str, list[str]] = defaultdict(list)
    for note in notes:
        identities[note.note_id].append(note.path)
    for identity, paths in identities.items():
        if len(paths) > 1:
            errors.append(f"Duplicate id {identity}: {', '.join(paths)}")
    graph = _graph_report(notes, attachments, warnings)
    with index.connect() as db:
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            errors.append(f"Index integrity: {integrity}")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            errors.append("Index foreign key check failed")
        indexed = {r[0]: r[1] for r in db.execute("SELECT path,digest FROM notes")}
        live = {note.path: note.digest for note in notes}
        if indexed != live:
            warnings.append("Index differs from files; run memory index")
        if missing_paths(db):
            warnings.append("Graph index is incomplete. Run memory index.")
        chunks = db.execute("SELECT count(*) FROM chunks").fetchone()[0]
        if chunks != db.execute("SELECT count(*) FROM search").fetchone()[0]:
            errors.append("FTS and chunk counts differ; rebuild index")
        vectors = db.execute("SELECT count(*) FROM vectors").fetchone()[0]
        missing_vectors = None
        if index.embedder is not None:
            covered = db.execute(
                "SELECT count(*) FROM vectors WHERE model=?", (index.embedder.key,)
            ).fetchone()[0]
            missing_vectors = chunks - covered
            if missing_vectors:
                warnings.append(
                    f"{missing_vectors} chunks lack vectors for the configured model. "
                    "Run memory index --embed or search to fill them."
                )
    state = Proposals(index)
    with state.connect() as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            errors.append("State database integrity check failed")
    interrupted = state.list("applying")
    if interrupted:
        errors.append(
            f"{len(interrupted)} interrupted proposals; inspect history and retry approval"
        )
    backups = sorted(Backups(index.settings).directory.glob("*.zip"))
    if not backups:
        warnings.append("No backup exists; run memory backup")
    else:
        try:
            Backups.verify(backups[-1])
        except (VaultError, OSError) as exc:
            errors.append(f"Latest backup: {exc}")
        if datetime.now(UTC).timestamp() - backups[-1].stat().st_mtime > 7 * 86400:
            warnings.append("Latest backup is older than seven days")
    return {
        "ok": not errors,
        "vault": str(index.settings.vault),
        "notes": len(notes),
        "graph": graph,
        "excluded": excluded,
        "chunks": chunks,
        "vectors": vectors,
        "missing_vectors": missing_vectors,
        "backups": len(backups),
        "latest_backup": str(backups[-1]) if backups else None,
        "errors": errors,
        "warnings": warnings,
    }
