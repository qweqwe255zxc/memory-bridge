"""Register verified Codex project names/locations, without importing or inventing chat history."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from memory_bridge.config import load_settings
from memory_bridge.git_bindings import prompt
from memory_bridge.index import MemoryIndex
from memory_bridge.models import project_key
from memory_bridge.projects import ProjectCheckpoint, Projects


def register(registry: Path, config: Path, *, apply: bool = False) -> list[dict]:
    rows = json.loads(registry.read_text(encoding="utf-8"))
    settings = load_settings(config)
    projects = Projects(MemoryIndex(settings))
    known = {project_key(p["project"]) for p in projects.list()}
    results = []
    for row in rows:
        if project_key(row["name"]) in known:
            results.append({"project": row["name"], "status": "already-registered"})
            continue
        checkpoint = ProjectCheckpoint(
            project=row["name"],
            kind="registration",
            summary=(
                "Codex registered the project name and location. "
                "Earlier session summaries, decisions and tasks have not been imported."
            ),
            source=f"codex:project-registry/{row['project_id']}",
            artifacts=[row["path"]] if row.get("path") else [],
        )
        if apply:
            results.append(prompt(settings, projects.save(checkpoint, apply=True)))
            known.add(project_key(checkpoint.project))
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
