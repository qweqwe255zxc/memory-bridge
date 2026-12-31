"""Compare MCP text results on synthetic notes. No project configuration is used."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from memory_bridge.config import Settings
from memory_bridge.index import MemoryIndex
from memory_bridge.projects import ProjectCheckpoint, Projects


def setup(folder: Path) -> Path:
    vault = folder / "vault"
    vault.mkdir()
    config = folder / "demo.toml"
    config.write_text('vault = "vault"\ndata_dir = "data"\nlanguage = "ru"\n')
    projects = Projects(MemoryIndex(Settings(vault=vault, data_dir=folder / "data", language="ru")))
    for name in ("Short", "Library"):
        projects.save(
            ProjectCheckpoint(
                project=name,
                summary="Каталог готов.",
                decisions=["SQLite"],
                next_steps=["Проверить CSV"],
                source="local:demo",
            ),
            apply=True,
        )
    for stage in ("Импорт ISBN", "Индекс по автору", "Запрос по названию", "Фильтр по году"):
        projects.save(
            ProjectCheckpoint(project="Library", summary=stage, source="local:demo"),
            apply=True,
        )
    projects.save(
        ProjectCheckpoint(
            project="Library",
            summary="Добавили экспорт CSV. Правило обработки заголовков в [[Format]].",
            completed=["Проверили UTF-8 и разбор заголовков в двух редакторах."],
            decisions=["SQLite остаётся основным хранилищем."],
            next_steps=["Проверить CSV с пропущенным автором."],
            artifacts=["src/export.py", "tests/test_export.py"],
            source="local:demo",
        ),
        apply=True,
    )
    (vault / "Format.md").write_text(
        "---\nproject: Library\ntype: decision\n---\n"
        "Разделитель — точка с запятой. Образец в [[Fixture]].\n"
    )
    (vault / "Fixture.md").write_text(
        "---\nproject: Library\n---\nВходной пример «Дюна;Герберт».\n"
    )
    return config


async def demo(folder: Path, count_tokens: bool) -> dict:
    encoding = None
    if count_tokens:
        import tiktoken  # Optional for this script only.

        encoding = tiktoken.get_encoding("o200k_base")

    def measure(*responses: str) -> dict[str, int]:
        row = {"bytes": sum(len(text.encode()) for text in responses)}
        if encoding:
            row["o200k_base"] = sum(len(encoding.encode_ordinary(text)) for text in responses)
        return row

    config = setup(folder)
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "memory_bridge.cli", "--config", str(config), "mcp", "--read-only"],
    )
    sizes = {}
    manual = []
    async with stdio_client(server) as streams, ClientSession(*streams) as client:
        await client.initialize()
        for project in ("Short", "Library"):
            sizes[project] = {}
            for mode in ("full", "compact"):
                args = {"project": project, "compact": mode == "compact"}
                result = await client.call_tool("memory_project_context", args)
                assert not result.isError and len(result.content) == 1
                text = result.content[0].text
                assert "SQLite" in text and "Проверить CSV" in text
                if mode == "full" and project == "Library":
                    manual.append(text)
                if mode == "compact" and project == "Library":
                    assert "точка с запятой" in text and "Дюна;Герберт" in text
                sizes[project][mode] = measure(text)
            assert sizes[project]["compact"]["bytes"] < sizes[project]["full"]["bytes"]
        for title in ("Format", "Fixture"):
            assert f"[[{title}]]" in manual[-1]
            linked = await client.call_tool("memory_get", {"note_id": title + ".md"})
            assert not linked.isError
            manual.append(linked.content[0].text)
        focus = await client.call_tool(
            "memory_project_context", {"project": "Library", "topic": "экспорт"}
        )
        assert not focus.isError
        for fact in ("экспорт CSV", "точка с запятой", "Дюна;Герберт"):
            assert fact in focus.content[0].text and any(fact in piece for piece in manual)
        sizes["csv_rule_and_example"] = {
            "full_and_two_gets": measure(*manual),
            "topic": measure(focus.content[0].text),
        }
        sizes["focused_result"] = focus.structuredContent
    return sizes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tokens", action="store_true", help="Use optional tiktoken o200k_base")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bridge-graph-") as directory:
        print(
            json.dumps(anyio.run(demo, Path(directory), args.tokens), ensure_ascii=False, indent=2)
        )
