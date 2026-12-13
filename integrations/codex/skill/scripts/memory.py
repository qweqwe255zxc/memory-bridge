"""Use the bound Memory Bridge executable from any workspace, without shell quoting."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    binding_path = Path(__file__).resolve().parents[1] / "connection.json"
    if not binding_path.is_file():
        print("Memory Bridge binding missing; run scripts/install_codex.py", file=sys.stderr)
        return 1
    binding = json.loads(binding_path.read_text(encoding="utf-8"))
    environment = {
        k: v
        for k, v in os.environ.items()
        if k not in ("MEMORY_BRIDGE_VAULT", "MEMORY_BRIDGE_CONFIG")
    }
    completed = subprocess.run(
        [binding["command"], "--config", binding["config"], *sys.argv[1:]],
        cwd=binding["root"],
        env=environment,
        check=False,
    )
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
