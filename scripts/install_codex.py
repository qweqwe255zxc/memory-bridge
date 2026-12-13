"""Install the prepared local MCP connection and project-memory skill for this user."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARKER_START = "<!-- memory-bridge:start -->"
MARKER_END = "<!-- memory-bridge:end -->"


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".memory-bridge-")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def prepare_vault(config: Path) -> Path:
    """Create a fresh vault or validate the exact vault selected by the user."""
    from memory_bridge.config import load_settings
    from memory_bridge.index import MemoryIndex
    from memory_bridge.initialize import initialize_vault

    if os.getenv("MEMORY_BRIDGE_VAULT") or os.getenv("MEMORY_BRIDGE_CONFIG"):
        raise ValueError("Unset MEMORY_BRIDGE_VAULT and MEMORY_BRIDGE_CONFIG before setup.")
    if not config.exists():
        vault = config.parent / "MemoryVault"
        if vault.is_symlink() or (vault.exists() and (not vault.is_dir() or any(vault.iterdir()))):
            raise ValueError("MemoryVault is not empty. Select an existing config with --config.")
        initialize_vault(vault)
        with config.open("x", encoding="utf-8") as stream:
            stream.write('vault = "MemoryVault"\nembeddings = "none"\n')
    settings = load_settings(config)
    MemoryIndex(settings).sync()
    return settings.vault


def install(
    home: Path,
    codex: str | None,
    config_path: Path,
    *,
    apply: bool = False,
    setup: bool = False,
    codex_home: Path | None = None,
) -> dict:
    # uv can keep the active project environment outside the checkout.
    prefix = Path(sys.prefix) if sys.prefix != sys.base_prefix else ROOT / ".venv"
    command = str(prefix / "bin/memory")
    server_args = ["--config", str(config_path.resolve()), "mcp", "--allow-project-writes"]
    codex_home = (codex_home or home / ".codex").expanduser().resolve()
    codex_config = codex_home / "config.toml"
    previous = tomllib.loads(codex_config.read_text()) if codex_config.exists() else {}
    existing = previous.get("mcp_servers", {}).get("memory-bridge")
    if existing is not None and (
        existing.get("command") != command or existing.get("args") != server_args
    ):
        raise ValueError(
            "A different memory-bridge server already exists; inspect it before replacing"
        )
    destination = home / ".agents/skills/memory-bridge"
    instructions = codex_home / "AGENTS.md"
    current = instructions.read_text() if instructions.exists() else ""
    start, end = current.find(MARKER_START), current.find(MARKER_END)
    if (start == -1) != (end == -1) or (start != -1 and end < start):
        raise ValueError("Incomplete Memory Bridge instruction markers; inspect global AGENTS.md")
    fragment = (ROOT / "integrations/codex/AGENTS.fragment.md").read_text().strip()
    block = f"{MARKER_START}\n{fragment}\n{MARKER_END}"
    if start != -1:
        updated = current[:start] + block + current[end + len(MARKER_END) :]
    else:
        updated = current.rstrip() + ("\n\n" if current.strip() else "") + block + "\n"
    plan = {
        "mcp_name": "memory-bridge",
        "command": command,
        "args": server_args,
        "skill": str(destination),
        "global_instructions": str(instructions),
        "project_save_mode": "append-only; only on explicit user request",
    }
    if not (apply or setup):
        return {"status": "preview", **plan}
    if not setup and not config_path.is_file():
        raise ValueError(f"Missing config: {config_path}. Run memory init first.")
    if not Path(command).is_file() or not os.access(command, os.X_OK):
        raise ValueError(f"Missing executable: {command}. Run uv sync --locked in this project.")
    if not existing and not shutil.which(codex or ""):
        raise ValueError("Codex CLI missing. Install it or pass --codex PATH.")
    if setup:
        binding = destination / "connection.json"
        if destination.exists() and any(destination.iterdir()):
            if not binding.is_file() or json.loads(binding.read_text()).get("config") != str(
                config_path.resolve()
            ):
                raise ValueError("Existing skill has a different binding. Review it before setup.")
        plan["vault"] = str(prepare_vault(config_path))
        codex_home.mkdir(parents=True, exist_ok=True)
    # Use native registration to preserve all other MCP/config settings.
    if not existing:
        subprocess.run(
            [codex, "mcp", "add", "memory-bridge", "--", command, *server_args],
            env={**os.environ, "CODEX_HOME": str(codex_home)},
            check=True,
            capture_output=True,
            text=True,
        )
    # Read back the native configuration; never print unrelated config or environment secrets.
    registered = tomllib.loads(codex_config.read_text())["mcp_servers"]["memory-bridge"]
    if registered.get("command") != command or registered.get("args") != server_args:
        raise ValueError("MCP registration did not match the prepared configuration")
    source = ROOT / "integrations/codex/skill"
    for file in source.rglob("*"):
        if file.is_file() and "__pycache__" not in file.parts:
            target = destination / file.relative_to(source)
            atomic_write(target, file.read_text(encoding="utf-8"))
    atomic_write(
        destination / "connection.json",
        json.dumps(
            {
                "root": str(ROOT),
                "command": command,
                "config": str(config_path.resolve()),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )
    if updated != current:
        atomic_write(instructions, updated)
    return {"status": "installed", **plan}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument(
        "--setup",
        action="store_true",
        help="Create or validate the vault, index it and install Codex integration",
    )
    parser.add_argument("--config", type=Path, default=ROOT / "memory-bridge.toml")
    parser.add_argument("--codex", default=shutil.which("codex"))
    args = parser.parse_args()
    try:
        profile = os.environ.get("CODEX_HOME")
        result = install(
            Path.home(),
            args.codex,
            args.config,
            apply=args.apply,
            setup=args.setup,
            codex_home=Path(profile) if profile else None,
        )
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))
