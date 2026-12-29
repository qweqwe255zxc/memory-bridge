from __future__ import annotations

import posixpath
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import PurePosixPath

from .backup import Backups
from .index import MemoryIndex
from .proposals import Proposals
from .vault import VaultError


def doctor(index: MemoryIndex) -> dict[str, object]:
    errors: list[str] = []
    warnings: list[str] = []
    notes = []
    attachments = set()
    names = set()
    excluded = 0
    try:
        paths = index.vault.paths(include_attachments=True)
        for path in paths:
            file = PurePosixPath(path)
            if file.suffix.lower() != ".md":
                attachments.add(path.casefold())
                names.add(file.name.casefold())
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
    note_paths = set()
    identities: dict[str, list[str]] = defaultdict(list)
    for note in notes:
        identities[note.note_id].append(note.path)
        note_paths.update((note.path.casefold(), note.path[:-3].casefold()))
        names.update(
            {
                note.path.casefold(),
                note.path[:-3].casefold(),
                PurePosixPath(note.path).stem.casefold(),
                note.title.casefold(),
            }
        )
        names.update(alias.casefold() for alias in note.aliases)
    for identity, paths in identities.items():
        if len(paths) > 1:
            errors.append(f"Duplicate id {identity}: {', '.join(paths)}")
    for note in notes:
        for link in note.links:
            target = link.split("#", 1)[0].strip().casefold()
            if not target:
                continue
            # Explicit relative paths must resolve to an indexed path, never a
            # same-named note in another folder or a file outside the vault.
            local = posixpath.normpath(
                (PurePosixPath(note.path).parent / target).as_posix().casefold()
            )
            if local in note_paths or local in attachments:
                continue
            if not target.startswith(("./", "../")) and (target in names or target in attachments):
                continue
            warnings.append(f"Unresolved wikilink in {note.path}: [[{link}]]")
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
        "excluded": excluded,
        "chunks": chunks,
        "vectors": vectors,
        "missing_vectors": missing_vectors,
        "backups": len(backups),
        "latest_backup": str(backups[-1]) if backups else None,
        "errors": errors,
        "warnings": warnings,
    }
