"""Register verified Codex project names/locations, without importing or inventing chat history."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from memory_bridge.config import load_settings
from memory_bridge.index import MemoryIndex
from memory_bridge.projects import ProjectCheckpoint, Projects


def register(registry: Path, config: Path, *, apply: bool = False) -> list[dict]:
    rows = json.loads(registry.read_text(encoding="utf-8"))
    projects = Projects(MemoryIndex(load_settings(config)))
    known = {p["project"].casefold() for p in projects.list()}
    results = []
    for row in rows:
        if row["name"].casefold() in known:
            results.append({"project": row["name"], "status": "already-registered"})
            continue
        checkpoint = ProjectCheckpoint(
            project=row["name"],
            kind="registration",
            summary=(
                "Проект зарегистрирован в Codex. Известны название и местоположение. "
                "Итоги старых чатов, решения и задачи ещё не импортированы."
            ),
            source=f"codex:project-registry/{row['project_id']}",
            artifacts=[row["path"]] if row.get("path") else [],
        )
        if apply:
            results.append(projects.save(checkpoint, apply=True))
        else:
            results.append(
                {"project": row["name"], "status": "preview", "checkpoint": checkpoint.model_dump()}
            )
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("registry", type=Path)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(
            register(args.registry, args.config, apply=args.apply), ensure_ascii=False, indent=2
        )
    )
