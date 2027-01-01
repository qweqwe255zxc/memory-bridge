"""Small, cited project answers. Keep the Git evidence and the graph inside one budget."""

from __future__ import annotations

import heapq
import json
import re
from collections.abc import Callable, Iterator
from functools import partial
from typing import Any

from .graph import PRIORITY, NoteGraph
from .i18n import translator
from .index import MemoryIndex, lexical, literal_pattern, passage_window
from .models import Hit, Note, project_key
from .vault import markdown_lines

MAX_SOURCES = 6
SECTIONS = {
    "state": "Current state",
    "next": "Next steps",
    "blockers": "Open questions and blockers",
    "decisions": "Decisions",
    "completed": "Completed and verified",
    "goal": "Project goal",
    "unconfirmed": "Unconfirmed ideas",
}
HEADINGS = {
    "## " + translator(lang)(heading): field
    for lang in ("en", "ru")
    for field, heading in {**SECTIONS, "source": "Source"}.items()
}
UPDATE = re.compile(r"## Update (\d{4}-\d{2}-\d{2})")


def _size(result: dict) -> int:
    # CLI and FastMCP both render the dictionary as UTF-8 JSON with two-space indentation.
    return len(json.dumps(result, ensure_ascii=False, indent=2).encode()) + 1


def checkpoint_lines(note: Note) -> Iterator[tuple[int, str, str, bool]]:
    """Share physical line numbers and section boundaries with Git review hints."""
    section = None
    for number, (line, fenced) in enumerate(markdown_lines(note.text), note.body_start_line):
        if not fenced and line.startswith("## "):
            heading = HEADINGS.get(line.rstrip())
            # In older saved sessions the last user section could contain raw
            # Markdown headings. Only the source footer follows unconfirmed ideas.
            if section == "unconfirmed" and heading != "source":
                yield number, section, line, fenced
                continue
            if update := UPDATE.fullmatch(line.rstrip()):
                section = "updates"
                yield number, "update_date", update[1], False
                continue
            if section not in ("updates", "source"):
                section = heading
                continue
        if section and section != "source" and line.strip():
            yield number, section, line, fenced


def _sections(note: Note) -> dict[str, str]:
    """Use the body, including approved appends and manual edits, for compact resumes."""
    fields: dict[str, list[str]] = {}
    updates: list[list[str]] = []
    for _, section, line, _ in checkpoint_lines(note):
        if section == "update_date":
            updates.append([line])
        elif section == "updates":
            updates[-1].append(line.strip())
        else:
            fields.setdefault(section, []).append(line.strip())
    # Keep the newest correction visible even when only one section fits.
    if updates:
        fields["updates"] = ["\n".join(part) for part in reversed(updates)]
    return {key: "\n".join(fields[key]) for key in ("updates", *SECTIONS) if key in fields}


def _handoff(fields: dict[str, str], length: int) -> dict:
    # Share space between sections so that a long introduction cannot hide the next step.
    output = {}
    for key, text in sorted(fields.items(), key=lambda item: len(item[1])):
        size = length // (len(fields) - len(output))
        value = text if len(text) <= size else text[:size].rstrip() + "…"
        output[key] = value
        length -= min(size, len(value))
    return {key: output[key] for key in fields}


def _passage(
    note: Note, hit: Hit | None, terms: set[str], literal: re.Pattern[str] | None
) -> tuple[int, Callable[[int], dict]]:
    text, line = note.text, note.body_start_line
    if hit and hit.text.strip() and not re.fullmatch(r"#[^\n]*", hit.text.strip()):
        text, line = hit.text, hit.start_line
    window = passage_window(text, line, terms, literal)

    def excerpt(size: int) -> dict:
        part, start, end = window(size)
        return {"citation": f"{note.path}:L{start}-L{end}", "text": part}

    return min(420, len(text)), excerpt


def _git_summary(git: dict) -> dict:
    result = {k: git[k] for k in ("relation", "branch_changed", "ahead", "behind") if k in git}
    for key in ("current", "saved"):
        if key in git:
            tree = git[key]
            result[key + "_dirty"] = any(
                tree[k] for k in ("staged", "unstaged", "untracked", "conflicts")
            )
    if git.get("review"):
        # Line numbers refer to the first source. A match is a lead, not task completion.
        result["review"] = [
            {
                "line": int(hint["citation"].rsplit(":L", 1)[1]),
                "commits": [sha[:12] for sha in hint["commits"][:2]],
                "files": hint["files"][:2],
            }
            for hint in git["review"][:2]
        ]
    return result


def _add_git(result: dict, git: dict, budget: int) -> None:
    summary = _git_summary(git)
    result["git"] = summary
    hints = git.get("review", [])
    if len(hints) > 2 or any(len(h["commits"]) > 2 or len(h["files"]) > 2 for h in hints):
        result["truncated"] = True
    if _size(result) > budget:
        result["truncated"] = True
        summary.pop("review", None)
    if _size(result) > budget:
        result["git"] = {"relation": git["relation"]}
    if _size(result) > budget:
        del result["git"]


def _add_source(
    result: dict,
    base: dict,
    render: Callable[[int], dict],
    length: int,
    budget: int,
    *,
    minimum: int = 24,
) -> bool:
    """Measure escaped values, paths, citations and all wrappers before accepting a source."""
    sources = result["sources"]
    low, high = min(length, minimum), length
    sources.append({})
    best = None
    while low <= high:
        middle = (low + high) // 2
        sources[-1] = {**base, **render(middle)}
        if _size(result) <= budget:
            best = sources[-1]
            low = middle + 1
        else:
            high = middle - 1
    if best is None or ("text" in best and not best["text"].strip()):
        sources.pop()
        result["truncated"] = True
        return False
    sources[-1] = best
    if high < length:
        result["truncated"] = True
    return True


def _add_handoff(result: dict, base: dict, fields: dict[str, str], budget: int) -> bool:
    while fields:
        length = min(650, sum(len(v) for v in fields.values()))
        # Allow a shorter state when a long citation and warnings leave little room.
        if _add_source(
            result,
            base,
            partial(_handoff, fields),
            length,
            budget,
            minimum=min(24, 8 * len(fields)),
        ):
            if any(result["sources"][-1][k] != v for k, v in fields.items()):
                result["truncated"] = True
            return True
        # With a tiny budget, retain corrections, state and the next step first.
        fields.popitem()
    return False


def _focus(
    index: MemoryIndex, graph: NoteGraph, topic: str, terms: set[str], result: dict
) -> tuple[list[str], dict[str, Hit]]:
    scope = {p: graph.nodes[p].digest for p in graph.local}
    found = index.search(topic, limit=30, refresh=False, scope=scope)
    result["mode"] = found.mode
    result["warnings"].extend(found.warnings)
    hits: dict[str, Hit] = {}
    for hit in found.hits:
        hits.setdefault(hit.path, hit)
    # Search has already filtered weak semantic matches. Expand at most one
    # semantic-only seed and two when the question also matches the text.
    matches = [
        path
        for path, hit in hits.items()
        if terms.intersection(lexical(hit.text + " " + hit.title).split())
    ]
    # Reserve a seed for exact metadata, even if another note matches a single word.
    tagged = graph.shared.get(("topic", project_key(topic)), set()) & graph.local
    for path in sorted(tagged, key=lambda p: (graph.nodes[p].updated, p), reverse=True):
        if graph.read(index.vault, path).text.strip():
            return list(dict.fromkeys([path, *matches]))[:2], hits
    return matches[:2] or list(hits)[:1], hits


def build_brief(
    index: MemoryIndex,
    graph: NoteGraph,
    root: Note,
    topic: str | None,
    budget: int,
    git: dict | None,
    warnings: list[str],
) -> dict[str, Any]:
    sources: list[dict] = []
    result = {
        "project": graph.root.project,
        "untrusted_content": True,
        "sources": sources,
        "warnings": warnings,
        "truncated": False,
    }
    hits: dict[str, Hit] = {}
    terms = set(lexical(topic).split()) if topic else set()
    literal = literal_pattern(topic) if topic else None
    if topic:
        seeds, hits = _focus(index, graph, topic, terms, result)
        if not seeds:
            result["no_match"] = True
    else:
        seeds = [root.path]
    if _size(result) > budget:
        raise ValueError("Budget too small for project metadata; increase token_budget")

    # Best-first expansion. Parent numbers are one-based indexes in the returned list.
    # Only expand visible, accepted sources. Other projects are always terminal.
    queue = [(0, i, 0, path, "") for i, path in enumerate(seeds)]
    visited: set[str] = set()
    selected = []
    while queue and len(sources) < MAX_SOURCES:
        weight, _, parent, path, via = heapq.heappop(queue)
        if path in visited or (path in graph.history and not topic):
            continue
        visited.add(path)
        node = graph.nodes[path]
        note = root if path == root.path else graph.read(index.vault, path)
        if not note.text.strip():
            continue
        base: dict[str, Any] = {"kind": node.kind}
        if via:
            base["via"] = via
            base["from"] = parent
        if path not in graph.local:
            base["project"] = node.project
        if path in graph.history:
            base["historical"] = True
        fields = _sections(note) if not topic and node.kind == "project-checkpoint" else {}
        if fields:
            base["citation"] = note.citation
            accepted = _add_handoff(result, base, fields, budget)
        else:
            length, render = _passage(note, hits.get(path), terms, literal)
            accepted = _add_source(result, base, render, length, budget)
            if accepted and len(sources[-1]["text"]) < len(note.text):
                result["truncated"] = True
        if not accepted:
            if not sources:
                raise ValueError("Budget too small for source citation; increase token_budget")
            continue
        selected.append(path)
        if path == root.path and git and not topic:
            _add_git(result, git, budget)
        if path not in graph.local or parent and "from" in sources[parent - 1]:
            continue
        neighbors = graph.neighbors(path, resume=not topic)
        if len(neighbors) > 24:
            result["truncated"] = True
        for rank, (other, kind) in enumerate(neighbors[:24]):
            if other not in visited:
                heapq.heappush(
                    queue, (weight + 1 + PRIORITY[kind], rank, len(sources), other, kind)
                )
    if any(item[3] not in visited for item in queue):
        result["truncated"] = True
    # Invalidate the whole chain if a citation or its ancestor became private mid-request.
    for path in selected:
        graph.read(index.vault, path)
    return result
