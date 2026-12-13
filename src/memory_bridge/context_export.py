from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime

import yaml

from .backup import Backups
from .index import MemoryIndex
from .proposals import Proposals
from .vault import FrontmatterLoader


def write_ai_context(index: MemoryIndex, markdown: str) -> dict[str, str]:
    path = "99_System/AI_Context.md"
    # This intentionally generated file is excluded from retrieval to prevent feedback loops.
    directory = index.settings.vault / "99_System"
    directory.mkdir(exist_ok=True)
    state = Proposals(index)
    with state.lock:
        target = index.settings.vault / path
        expected = None
        before = None
        metadata = {}
        if target.exists() or target.is_symlink():
            # Read using descriptor safety while allowing the exclusion frontmatter.
            raw = index.vault._read(path)
            lines = raw.decode("utf-8-sig").splitlines()
            try:
                end = lines.index("---", 1)
                metadata = yaml.load("\n".join(lines[1:end]), Loader=FrontmatterLoader)
            except (ValueError, yaml.YAMLError):
                metadata = {}
            if (
                not lines
                or lines[0] != "---"
                or not isinstance(metadata, dict)
                or metadata.get("memory_bridge") != "exclude"
                or not (
                    metadata.get("type") == "generated-context"
                    or (
                        metadata.get("type") == "template"
                        and metadata.get("source") == "memory-bridge:init"
                    )
                )
            ):
                raise ValueError("AI_Context.md is user-authored; export to stdout instead")
            expected = hashlib.sha256(raw).hexdigest()
            before = raw.decode("utf-8-sig")
        backup = Backups(index.settings).create()
        now = datetime.now(UTC).isoformat()
        metadata.update(
            {
                "memory_bridge": "exclude",
                "type": "generated-context",
                "id": metadata.get("id", str(uuid.uuid4())),
                "source": "memory-bridge:context-export",
                "created": metadata.get("created", now),
                "updated": now,
                "tags": ["context"],
                "confidence": 0.5,
                "status": "active",
                "sensitivity": "personal",
            }
        )
        # Keep the exclusion marker first for easy inspection in Obsidian.
        ordered = {"memory_bridge": "exclude", **metadata}
        content = "---\n" + yaml.safe_dump(ordered, allow_unicode=True, sort_keys=False)
        content += "---\n\n" + markdown
        # The ordinary writer checks privacy for updates; generated files need a raw hash check.
        index.vault.write_atomic(path, content, expected, allow_excluded=True)
        state.log_export(path, before, content, str(backup))
    return {"path": str(target), "backup": str(backup)}
