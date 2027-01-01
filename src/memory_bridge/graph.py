"""Local note graph. Index references, never follow them on the filesystem."""

from __future__ import annotations

import json
import posixpath
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath

from .models import Note, is_archived, project_identity, project_key, session_order, updated_at
from .vault import Vault, VaultError, markdown_lines

# Store unresolved references. A target can appear, change aliases or disappear
# without the source changing. Resolve against the current inventory at query time.
SCHEMA = """
CREATE TABLE IF NOT EXISTS graph_terms(
    path TEXT NOT NULL REFERENCES notes(path) ON DELETE CASCADE,
    kind TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(path, kind, value)
) WITHOUT ROWID;
"""
VERSION = "1"
MAX_SHARED = 32
HUB_KINDS = {"project", "decision", "task", "issue", "error"}
GENERIC_TAGS = {
    "project",
    "handoff",
    "personal",
    "personal-os",
    "task",
    "decision",
    "note",
    "error",
}
FILE = re.compile(r"(?<![\w./:-])(?:[\w.-]+/)*[\w-][\w.-]*\.[a-zA-Z0-9]{1,12}(?![\w/-]|\.\w)")
WIKILINK = re.compile(r"(?<!\\)\[\[([^\[\]|]+)(?:\|[^\]]+)?\]\]")
PRIORITY = {"link": 0, "backlink": 1, "file": 2, "commit": 3, "topic": 4, "tag": 5, "project": 6}


class LinkTargets:
    """Resolve Obsidian paths and short names against an inventory, never the filesystem."""

    def __init__(self):
        self.names: dict[str, set[str]] = defaultdict(set)
        self.paths: dict[str, set[str]] = defaultdict(set)

    def add(self, path: str, title: str) -> None:
        self.paths[project_key(path[:-3])].add(path)
        self.names[project_key(PurePosixPath(path).stem)].add(path)
        self.names[project_key(title)].add(path)

    def resolve(self, source: str, link: str) -> set[str]:
        target = project_key(link.partition("#")[0]).removesuffix(".md")
        parent = project_key(posixpath.dirname(source))
        local = posixpath.normpath(posixpath.join(parent, target))
        if target.startswith(("../", "./")):
            return self.paths.get(local, set())
        if "/" in target:
            return self.paths.get(target) or self.paths.get(local, set())
        return self.names.get(target, set())


def _references(text: str) -> Iterator[tuple[str, str]]:
    # Obsidian Bases queries and fenced examples are data, not project connections.
    for line, fenced in markdown_lines(text):
        if fenced:
            continue
        prose = re.sub(r"`[^`]*`", " ", line)
        for link in WIKILINK.finditer(prose):
            yield "link", link[1]
        for tag in re.findall(r"(?<![\w#])#([\w/-]+)", WIKILINK.sub(" ", prose)):
            if project_key(tag) not in GENERIC_TAGS:
                yield "tag", project_key(tag)
        # Backticks are common around actual source paths.
        for match in FILE.finditer(WIKILINK.sub(" ", line)):
            path = match[0]
            if "/" in path or ("_" in path or path.count(".") == 1) and not path[0].isdigit():
                yield "file", path


def note_terms(note: Note) -> Iterator[tuple[str, str]]:
    for alias in note.aliases:
        yield "alias", project_key(alias)
    tags = note.metadata.get("tags", [])
    for tag in [tags] if isinstance(tags, str) else tags or []:
        key = project_key(tag.lstrip("#"))
        if key not in GENERIC_TAGS:
            yield "tag", key
    metadata = note.metadata
    topic = metadata.get("topic")
    if isinstance(topic, str):
        yield "topic", project_key(topic)
    for name in ("files", "artifacts"):
        values = metadata.get(name, [])
        for value in values if isinstance(values, list) else [values]:
            if isinstance(value, str) and FILE.fullmatch(value):
                yield "file", value
    git = metadata.get("git")
    head = git.get("head") if isinstance(git, dict) else None
    for commit in (head, metadata.get("commit")):
        if isinstance(commit, str) and re.fullmatch(r"[a-fA-F0-9]{40}(?:[a-fA-F0-9]{24})?", commit):
            yield "commit", commit.lower()
    yield from _references(note.text)


def index_terms(db: sqlite3.Connection, note: Note) -> None:
    terms = set()
    for kind, value in note_terms(note):
        if kind == "link":
            value = project_key(value.partition("#")[0])
        if value and len(value) <= 512:
            terms.add((note.path, kind, value))
        if len(terms) >= 512:
            break
    # An older client can replace a document, cascading away all its terms.
    # Distinguish this case from a document with no graph terms of its own.
    if not terms:
        terms.add((note.path, "empty", ""))
    db.executemany("INSERT INTO graph_terms VALUES(?,?,?)", sorted(terms))


def missing_paths(db: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in db.execute(
            "SELECT path FROM notes WHERE NOT EXISTS "
            "(SELECT 1 FROM graph_terms WHERE graph_terms.path=notes.path)"
        )
    }


@dataclass(frozen=True)
class Node:
    path: str
    digest: str
    project: str
    identity: str
    kind: str
    updated: datetime

    @property
    def owner(self) -> tuple[str, str]:
        return self.identity, project_key(self.project)

    @property
    def resume_order(self) -> tuple:
        return (
            self.kind == "project-checkpoint",
            self.kind == "project",
            self.kind == "project-registration",
            session_order(self.path, self.updated),
        )


def _node(
    relative: str,
    title: str,
    digest: str,
    meta: dict,
    owners: dict[str, dict[str, str]],
    registered_ids: dict[str, set[str]],
) -> Node | None:
    path = PurePosixPath(relative)
    name = meta.get("project")
    identity = meta.get("project_id")
    if not name:
        folder = path.parts[1] if path.parts[0] == "02_Projects" and len(path.parts) > 2 else ""
        key = identity or folder
        if isinstance(key, str) and key in owners:
            if len(owners[key]) != 1:
                return None
            name, identity = next(iter(owners[key].values())), key
        elif path.parts[0] == "02_Projects":
            name = folder or title
    if not isinstance(name, str) or not name.strip():
        return None
    if not identity and (ids := registered_ids.get(project_key(name))):
        # Older project cards can have a hand-written ID. Match a name-only
        # note to that ID only when the mapping is unambiguous in both directions.
        if len(ids) != 1:
            return None
        identity = next(iter(ids))
        if len(owners[identity]) != 1:
            return None
    kind = meta.get("personal") or meta.get("type")
    if not isinstance(kind, str) or not re.fullmatch(r"[\w-]{1,40}", kind):
        kind = "note"
    return Node(
        relative,
        digest,
        name,
        identity if isinstance(identity, str) and identity else project_identity(name),
        kind,
        updated_at(meta),
    )


def project_nodes(
    rows: Iterable[tuple[str, str, str, dict]], *, include_archived: bool = False
) -> dict[str, Node]:
    owners: dict[str, dict[str, str]] = defaultdict(dict)
    registered_ids: dict[str, set[str]] = defaultdict(set)
    active = []
    for row in rows:
        meta = row[3]
        if not include_archived and is_archived(meta):
            continue
        active.append(row)
        name, identity = meta.get("project"), meta.get("project_id")
        if isinstance(name, str) and name.strip() and isinstance(identity, str) and identity:
            owners[identity][project_key(name)] = name
            if row[0].startswith("02_Projects/"):
                registered_ids[project_key(name)].add(identity)
    return {node.path: node for row in active if (node := _node(*row, owners, registered_ids))}


class NoteGraph:
    """Edges are explicit links, shared terms and a project hub, never inferred facts."""

    def __init__(self, db: sqlite3.Connection, project: str, *, cross_project: bool):
        targets = LinkTargets()
        rows = db.execute("SELECT path,title,digest,metadata FROM notes ORDER BY path")
        self.nodes = project_nodes((p, t, d, json.loads(m)) for p, t, d, m in rows)
        # Even an out-of-scope duplicate makes a short link ambiguous.
        for path, title in db.execute("SELECT path,title FROM notes"):
            targets.add(path, title)
        key = project_key(project)
        matches = [
            n for n in self.nodes.values() if n.identity == project or project_key(n.project) == key
        ]
        if not matches:
            raise VaultError("Project not found or excluded; list projects before choosing one")
        if len({n.owner for n in matches}) != 1:
            raise VaultError("Ambiguous project name; select its exact project_id")
        self.history = self._history()
        # An empty project card still identifies the project, but cannot serve
        # as a cited source. Never substitute a previous session for the latest.
        nonempty = {row[0] for row in db.execute("SELECT DISTINCT path FROM chunks")}
        self.root = max(
            (n for n in matches if n.path not in self.history),
            key=lambda n: (n.path in nonempty, n.resume_order),
        )
        # Registrations are useful only before the first session or card.
        self.local = {n.path for n in matches if n.kind != "project-registration" or n == self.root}
        eligible = set(self.local)
        if cross_project:
            eligible.update(
                n.path
                for n in self.nodes.values()
                if n.kind != "project-registration"
                and n.identity != self.root.identity
                and project_key(n.project) != project_key(self.root.project)
            )
        self.edges: dict[str, dict[str, str]] = defaultdict(dict)
        self.shared: dict[tuple[str, str], set[str]] = defaultdict(set)
        self.keys: dict[str, list[tuple[str, str]]] = defaultdict(list)
        self._connect(db, eligible, targets)

    def _history(self) -> set[str]:
        # Only the newest checkpoint per project can be current, even across a link.
        latest: dict[tuple[str, str], Node] = {}
        history = set()
        for node in self.nodes.values():
            if node.kind != "project-checkpoint":
                continue
            key = node.owner
            previous = latest.get(key)
            if previous is None:
                latest[key] = node
                continue
            older, latest[key] = sorted((previous, node), key=lambda n: n.resume_order)
            history.add(older.path)
        return history

    def _connect(
        self,
        db: sqlite3.Connection,
        eligible: set[str],
        targets: LinkTargets,
    ) -> None:
        references = []
        for path, kind, value in db.execute(
            "SELECT path,kind,value FROM graph_terms WHERE kind != 'empty'"
        ):
            if kind == "alias":
                targets.names[value].add(path)
            elif path in eligible:
                if kind == "link":
                    references.append((path, value))
                else:
                    self.keys[path].append((kind, value))
                    self.shared[kind, value].add(path)
        for path, target in references:
            options = targets.resolve(path, target)
            if len(options) != 1:
                continue
            other = next(iter(options))
            if other == path or other not in eligible:
                continue
            if path not in self.local and other not in self.local:
                continue
            self.edges[path][other] = "link"
            self.edges[other].setdefault(path, "backlink")

    def read(self, vault: Vault, path: str) -> Note:
        note = vault.read(path)
        if note.digest != self.nodes[path].digest:
            raise VaultError("Note changed during graph lookup. Retry the request.")
        return note

    def neighbors(self, path: str, *, resume: bool) -> list[tuple[str, str]]:
        # Never construct a clique of all notes carrying a common term.
        adjacent = dict(self.edges.get(path, {}))
        for kind, value in self.keys.get(path, []):
            members = self.shared[kind, value]
            if len(members) > MAX_SHARED:
                continue
            for other in members:
                if other not in self.local and kind != "topic":
                    continue
                if other not in adjacent or PRIORITY[kind] < PRIORITY[adjacent[other]]:
                    adjacent[other] = kind
        if resume and path == self.root.path:
            for other in self.local:
                if self.nodes[other].kind in HUB_KINDS:
                    adjacent.setdefault(other, "project")
        adjacent.pop(path, None)
        # Stable path order breaks ties between equally recent neighbors.
        ordered = sorted(p for p in adjacent if not resume or p not in self.history)
        ordered.sort(key=lambda p: self.nodes[p].updated, reverse=True)
        ordered.sort(key=lambda p: PRIORITY[adjacent[p]])
        return [(p, adjacent[p]) for p in ordered]
