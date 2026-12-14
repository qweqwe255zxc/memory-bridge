"""Exercise the actual CLI -> Markdown -> SQLite -> MCP vertical in a temporary vault."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def smoke(model: Path | None) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="memory-bridge-smoke-") as folder:
        root = Path(folder)
        vault = root / "MemoryVault"
        config = root / "bridge.toml"
        args = [sys.executable, "-m", "memory_bridge.cli", "--config", str(config)]

        def cli(*command: str) -> dict:
            completed = subprocess.run(
                [*args, *command],
                check=True,
                capture_output=True,
                text=True,
                cwd=root,
                env={
                    k: v
                    for k, v in os.environ.items()
                    if k not in {"MEMORY_BRIDGE_VAULT", "MEMORY_BRIDGE_CONFIG", "PYTHONPATH"}
                },
            )
            return json.loads(completed.stdout)

        cli("init", str(vault), "--git")
        with config.open("a", encoding="utf-8") as stream:
            stream.write('data_dir = "data"\n')
        if model:
            with config.open("a") as stream:
                # Replace init's lexical default without duplicating a TOML key.
                stream.write(f"model_path = {json.dumps(str(model.resolve()))}\n")
            config.write_text(
                config.read_text().replace(
                    'embeddings = "none"', 'embeddings = "sentence-transformers"'
                )
            )
        proposal = cli(
            "propose",
            "Imported the catalog into SQLite and started the CSV export.",
            "--title",
            "Catalog progress",
            "--source",
            "smoke:user-confirmed",
        )
        assert not list((vault / "00_Inbox").glob("*.md"))
        applied = cli("approve", proposal["id"], "--yes")
        report = cli("index", *(["--embed"] if model else []))
        result = cli("search", "SQLite")
        assert result["hits"][0]["note_id"] == proposal["id"]

        async def mcp_roundtrip():
            parameters = StdioServerParameters(command=sys.executable, args=[*args[1:], "mcp"])
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    found = await session.call_tool("memory_search", {"query": "SQLite"})
                    fetched = await session.call_tool("memory_get", {"note_id": proposal["id"]})
                    assert not found.isError and not fetched.isError
                    assert "CSV" in json.dumps(fetched.structuredContent)
                    return found.structuredContent["mode"]

        mode = anyio.run(mcp_roundtrip)
        backup = cli("backup")
        restored = cli("restore", backup["backup"], str(root / "Restored"))
        assert (Path(restored["vault"]) / applied["path"]).read_bytes() == (
            vault / applied["path"]
        ).read_bytes()
        diagnosis = cli("doctor")
        assert diagnosis["ok"]
        return {
            "vertical_scenario": "passed",
            "created_notes": len(result["hits"]),
            "cli_mode": result["mode"],
            "mcp_mode": mode,
            "indexed_chunks": report["chunks"],
            "backup_restore": "passed",
            "doctor": diagnosis["ok"],
            "vault_is_temporary": True,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path)
    print(json.dumps(smoke(parser.parse_args().model), ensure_ascii=False, indent=2))
