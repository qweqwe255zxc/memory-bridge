from __future__ import annotations

import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path

import yaml

from .i18n import translator

DIRECTORIES = (
    "00_Inbox",
    "01_Profile",
    "02_Projects",
    "03_Learning/Programming",
    "03_Learning/Machine_Learning",
    "03_Learning/English",
    "03_Learning/Exams",
    "04_Decisions",
    "05_Conversations/ChatGPT",
    "05_Conversations/Claude",
    "06_Resources",
    "07_Archive",
    "99_System",
)


def initialize_vault(path: Path, *, git: bool = False, language: str = "en") -> dict[str, object]:
    path = path.expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name in DIRECTORIES:
        directory = path / name
        if directory.is_symlink() or not directory.resolve().is_relative_to(path):
            raise ValueError("Vault structure contains a symlink")
        directory.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC).isoformat()
    tr = translator(language)
    templates = {
        "01_Profile/About.md": ("About", tr("Include only information you want to share.")),
        "01_Profile/Preferences.md": ("Preferences", tr("List your confirmed preferences.")),
        "01_Profile/Goals.md": ("Goals", tr("Add goals, deadlines and completion criteria.")),
        "99_System/Memory_Index.md": (
            "Memory Index",
            "\n".join(f"- [[{name}]]" for name in ("About", "Preferences", "Goals", "AI_Context")),
        ),
        "99_System/AI_Context.md": (
            "AI Context",
            tr("Run `memory context 'topic' --write-ai-context` to build a context file."),
        ),
    }
    created = []
    for relative, (title, text) in templates.items():
        meta = {
            "id": str(uuid.uuid4()),
            "title": title,
            "type": "template",
            "created": now,
            "updated": now,
            "tags": [],
            "source": "memory-bridge:init",
            "confidence": 0,
            "status": "active",
            "sensitivity": "personal",
            "memory_bridge": "exclude",
        }
        content = "---\n" + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
        content += f"---\n\n# {title}\n\n{text}\n"
        try:
            with (path / relative).open("x", encoding="utf-8") as stream:
                stream.write(content)
            created.append(relative)
        except FileExistsError:
            pass
    ignore = path / ".gitignore"
    try:
        with ignore.open("x", encoding="utf-8") as stream:
            stream.write(".obsidian/workspace*.json\n.DS_Store\n.trash/\n")
    except FileExistsError:
        pass
    if git and not (path / ".git").exists():
        subprocess.run(
            ["git", "-C", str(path), "init", "-b", "main"],
            check=True,
            capture_output=True,
            text=True,
        )
    return {"vault": str(path), "created": created, "git": (path / ".git").exists()}
