"""Save and resume a synthetic project across two independent stdio servers."""

import json
import sys
import tempfile
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def call(config, tool, arguments, mode):
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "memory_bridge.cli", "--config", str(config), "mcp", mode],
    )
    async with stdio_client(server) as streams, ClientSession(*streams) as client:
        await client.initialize()
        result = await client.call_tool(tool, arguments)
        if result.isError or not result.structuredContent:
            raise RuntimeError(f"{tool} failed: {result.content}")
        return result.structuredContent


async def demo(root: Path):
    vault = root / "Заметки Demo "
    vault.mkdir()
    config = root / "bridge.toml"
    config.write_text('vault = "Заметки Demo "\ndata_dir = "data"\n', encoding="utf-8")
    checkpoint = {
        "project": "Demo",
        "summary": "Выбрали хранилище",
        "decisions": ["Используем SQLite"],
        "next_steps": ["Добавить экспорт CSV"],
        "source": "local:demo",
    }
    print("1   memory_save_project   /   Demo", flush=True)
    saved = await call(
        config, "memory_save_project", {"checkpoint": checkpoint}, "--allow-project-writes"
    )
    if saved["status"] != "saved":
        raise RuntimeError("The note was not saved")
    note = vault / saved["path"]
    original = note.read_bytes()
    text = original.decode()
    if list(vault.rglob("*.md")) != [note]:
        raise RuntimeError("Expected exactly one Markdown note")
    print("saved   " + saved["path"])
    print("\nMarkdown")
    for line in text.split("---\n", 2)[-1].splitlines():
        if line.startswith("- "):
            print(line)
    print("\n2   memory_project_context   /   Demo", flush=True)
    result = await call(config, "memory_project_context", {"project": "Demo"}, "--read-only")
    if result["path"] != saved["path"] or saved["citation"] not in result["markdown"]:
        raise RuntimeError("The citation does not match the saved note")
    source = json.loads(result["markdown"].split("SOURCE ", 1)[1])
    for key in ("decisions", "next_steps"):
        value = checkpoint[key][0]
        if value not in text or value not in source["text"]:
            raise RuntimeError(f"Missing {key}")
        print(next(line for line in source["text"].splitlines() if value in line))
    if note.read_bytes() != original or list(vault.rglob("*.md")) != [note]:
        raise RuntimeError("Reading changed the vault")
    print("\nPASS   2 MCP processes   /   1 note   /   no changes on read")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="bridge-demo-") as directory:
        anyio.run(demo, Path(directory))
