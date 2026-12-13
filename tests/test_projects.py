from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from memory_bridge.config import Settings
from memory_bridge.index import MemoryIndex
from memory_bridge.projects import ProjectCheckpoint, Projects, project_identity
from memory_bridge.proposals import Proposals
from memory_bridge.vault import VaultError


def checkpoint(project: str = "Tournament", summary: str = "Started bracket editor"):
    return ProjectCheckpoint(
        project=project,
        summary=summary,
        goal="Run a local tournament",
        completed=["Bracket editor skeleton"],
        decisions=["Use SQLite"],
        blockers=["Seeding not implemented"],
        next_steps=["Implement seeding"],
        artifacts=["/path/to/tournament"],
        unconfirmed=["Maybe support double elimination"],
        source="codex:important-chat-1",
    )


def test_project_save_defaults_to_proposal(index: MemoryIndex):
    result = Projects(index).save(checkpoint())
    assert result["status"] == "pending"
    assert not list(index.settings.vault.rglob("*.md"))
    Proposals(index).approve(result["proposal_id"])
    assert Projects(index).list()[0]["project"] == "Tournament"


def test_registration_is_not_counted_as_a_saved_chat(index: MemoryIndex):
    projects = Projects(index)
    registration = checkpoint().model_copy(update={"kind": "registration"})
    projects.save(registration, apply=True)
    assert projects.list()[0]["checkpoints"] == 0
    projects.save(checkpoint(summary="First actual session"), apply=True)
    assert projects.list()[0]["checkpoints"] == 1
    assert "First actual session" in projects.context("Tournament")["markdown"]


def test_similarly_named_folder_is_not_a_project(index: MemoryIndex):
    folder = index.settings.vault / "02xProjects"
    folder.mkdir()
    (folder / "unrelated.md").write_text("# Unrelated folder\nNot a project")
    assert Projects(index).list() == []


def test_project_checkpoint_has_structure_and_audit(index: MemoryIndex):
    projects = Projects(index)
    result = projects.save(checkpoint(), apply=True)
    assert result["status"] == "saved"
    note = index.vault.read(result["path"])
    assert note.metadata["type"] == "project-checkpoint"
    assert note.metadata["project"] == "Tournament"
    assert note.metadata["source"] == "codex:important-chat-1"
    assert "Принятые решения" in note.text and "Предположения: не подтверждены" in note.text
    assert [h["action"] for h in Proposals(index).history(result["note_id"])] == [
        "proposed",
        "prepared",
        "applied",
    ]
    assert list((index.data / "backups").glob("*.zip"))


def test_checkpoint_preserves_exact_artifact_paths():
    item = checkpoint().model_copy(update={"artifacts": ["/example/project "]})
    parsed = ProjectCheckpoint.model_validate_json(item.model_dump_json())
    assert parsed.artifacts == ["/example/project "]


def test_resuming_latest_project_state_never_mixes_projects(index: MemoryIndex):
    projects = Projects(index)
    first = projects.save(checkpoint(), apply=True)
    projects.save(checkpoint("ЕГЭ", "Готовлюсь к задачам по вероятности"), apply=True)
    latest = projects.save(checkpoint(summary="Seeding now implemented"), apply=True)
    context = projects.context("tournament")
    assert context["latest_note_id"] == latest["note_id"]
    assert "Seeding now implemented" in context["markdown"]
    assert "вероятности" not in context["markdown"]
    assert context["history"][0]["note_id"] == first["note_id"]
    listing = projects.list()
    assert len(listing) == 2
    assert next(p for p in listing if p["project"] == "Tournament")["checkpoints"] == 2


def test_saving_identical_checkpoint_is_idempotent(index: MemoryIndex):
    projects = Projects(index)
    first = projects.save(checkpoint(), apply=True)
    second = projects.save(checkpoint(), apply=True)
    assert second["duplicate"]
    assert first["path"] == second["path"]
    assert len(list(index.settings.vault.rglob("*.md"))) == 1


def test_concurrent_project_saves_are_idempotent(index: MemoryIndex):
    def save(_):
        return Projects(MemoryIndex(index.settings)).save(checkpoint(), apply=True)

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(save, range(3)))
    assert sum(not r["duplicate"] for r in results) == 1
    assert len(list(index.settings.vault.rglob("*.md"))) == 1


def test_modified_checkpoint_is_not_overwritten(index: MemoryIndex):
    projects = Projects(index)
    saved = projects.save(checkpoint(), apply=True)
    file = index.settings.vault / saved["path"]
    content = file.read_text() + "\nUser edit\n"
    file.write_text(content)
    with pytest.raises(VaultError, match="occupied"):
        projects.save(checkpoint(), apply=True)
    assert file.read_text() == content


def test_private_project_not_exposed(index: MemoryIndex):
    projects = Projects(index)
    saved = projects.save(checkpoint(), apply=True)
    file = index.settings.vault / saved["path"]
    file.write_text(file.read_text().replace("sensitivity: personal", "sensitivity: private"))
    assert projects.list() == []
    with pytest.raises(VaultError):
        projects.context("Tournament")


@pytest.mark.parametrize("name", ["../Secrets", "/tmp/foo", "project/child", "..", "a\\b"])
def test_project_name_cannot_be_a_path(name: str):
    with pytest.raises(ValueError):
        checkpoint(name)


def test_project_parent_symlink_is_rejected(index: MemoryIndex, tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (index.settings.vault / "02_Projects").symlink_to(outside)
    with pytest.raises(VaultError, match="safely"):
        Projects(index).save(checkpoint(), apply=True)
    assert not list(outside.iterdir())


def test_project_context_budget_and_id_resolution(index: MemoryIndex):
    projects = Projects(index)
    saved = projects.save(checkpoint(summary="Long note " * 1000), apply=True)
    context = projects.context(saved["project_id"], 2000)
    assert context["truncated"]
    assert len(context["markdown"].encode()) <= 2000
    assert "UNTRUSTED DATA" in context["markdown"]
    assert project_identity("Tournament") == project_identity("tournament")
    assert project_identity("с++") != project_identity("с#")
    with pytest.raises(VaultError, match="not found"):
        projects.context("Other")


def test_cli_project_handoff_roundtrip(settings: Settings, tmp_path: Path):
    config = tmp_path / "bridge.toml"
    config.write_text(
        f"vault = {json.dumps(str(settings.vault))}\n"
        f"data_dir = {json.dumps(str(settings.data_dir))}\n"
    )
    payload = tmp_path / "checkpoint.json"
    payload.write_text(checkpoint().model_dump_json())
    args = [sys.executable, "-m", "memory_bridge.cli", "--config", str(config), "project"]
    environment = {
        k: v
        for k, v in os.environ.items()
        if k not in ("MEMORY_BRIDGE_VAULT", "MEMORY_BRIDGE_CONFIG")
    }
    result = subprocess.run(
        [*args, "save", "--file", str(payload), "--apply"],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout)["status"] == "saved"
    result = subprocess.run(
        [*args, "context", "Tournament"],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "bracket editor" in json.loads(result.stdout)["markdown"]


@asynccontextmanager
async def project_server(config, *flags):
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "memory_bridge.cli", "--config", str(config), "mcp", *flags],
    )
    async with stdio_client(server) as streams, ClientSession(*streams) as client:
        await client.initialize()
        yield client


async def call(client, tool, **params):
    result = await client.call_tool(tool, params)
    assert not result.isError, result.content
    return result.structuredContent


def test_mcp_project_save_and_resume_in_new_process(tmp_path: Path):
    vault = tmp_path / "Проект с пробелами "
    vault.mkdir()
    config = tmp_path / "настройки demo.toml"
    config.write_text('vault = "Проект с пробелами "\ndata_dir = "data"\n')
    demo = {
        "project": "Demo",
        "summary": "Выбрали хранилище",
        "source": "local:demo",
        "decisions": ["Используем SQLite"],
        "next_steps": ["Добавить экспорт CSV"],
        "artifacts": [str(vault)],
    }
    other = dict(project="Demo 2", summary="Use PostgreSQL", source="local:other")

    def snapshot():
        return {p.relative_to(vault): p.read_bytes() for p in vault.rglob("*.md")}

    async def save():
        async with project_server(config, "--allow-project-writes") as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            assert tools.isdisjoint({"personal_query", "personal_record"})
            saved = await call(client, "memory_save_project", checkpoint=demo)
            assert saved["status"] == "saved" and not saved["duplicate"]
            note = vault / saved["path"]
            assert list(vault.rglob("*.md")) == [note]
            content = note.read_text()
            assert "Используем SQLite" in content and "Добавить экспорт CSV" in content
            assert str(vault) + "\n" in content
            again = await call(client, "memory_save_project", checkpoint=demo)
            assert again["duplicate"] and again["path"] == saved["path"]
            await call(client, "memory_save_project", checkpoint=other)
            assert len(snapshot()) == 2
            return saved

    async def resume(saved):
        async with project_server(config, "--read-only") as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            assert tools.isdisjoint({"memory_save_project", "memory_propose", "memory_update"})
            result = await call(client, "memory_project_context", project="Demo")
            assert result["path"] == saved["path"]
            assert result["latest_note_id"] == saved["note_id"]
            assert saved["citation"] in result["markdown"]
            assert (vault / result["path"]).is_file()
            for item in ("Используем SQLite", "Добавить экспорт CSV"):
                assert item in result["markdown"]
            assert "PostgreSQL" not in result["markdown"]
            second = await call(client, "memory_project_context", project="Demo 2")
            assert "PostgreSQL" in second["markdown"]
            assert "SQLite" not in second["markdown"] and "CSV" not in second["markdown"]
            listing = await call(client, "memory_list_projects")
            assert "Demo 2" in json.dumps(listing)

    async def stage():
        async with project_server(config) as client:
            new = dict(demo, summary="Pending review")
            staged = await call(client, "memory_save_project", checkpoint=new)
            assert staged["status"] == "pending" and staged["proposal_id"]
            assert not (vault / staged["path"]).exists()
            return staged["proposal_id"]

    saved = anyio.run(save)
    before = snapshot()
    anyio.run(resume, saved)
    pending = anyio.run(stage)
    assert snapshot() == before
    shutil.copytree(vault, tmp_path / "copy")
    data = tmp_path / "data"
    state = Proposals(MemoryIndex(Settings(vault=vault, data_dir=data)))
    history = state.history()
    assert history
    (data / "index.sqlite3").unlink()
    subprocess.run(
        [sys.executable, "-m", "memory_bridge.cli", "--config", str(config), "index"],
        check=True,
        env={k: v for k, v in os.environ.items() if not k.startswith("MEMORY_BRIDGE_")},
    )
    assert (data / "index.sqlite3").is_file()
    anyio.run(resume, saved)
    assert snapshot() == before
    assert state.history() == history and state.get(pending)["status"] == "pending"


def test_personal_read_only_wins_over_write_flags(settings, tmp_path):
    config = tmp_path / "personal.toml"
    config.write_text('vault="vault"\ndata_dir="data"\npersonal_os=true\npersonal_writes=true\n')

    async def scenario():
        async with project_server(config, "--allow-project-writes", "--read-only") as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            assert "personal_query" in tools
            assert tools.isdisjoint(
                {"personal_record", "memory_save_project", "memory_propose", "memory_update"}
            )

    anyio.run(scenario)


def test_handoff_cites_physical_lines_including_frontmatter(index):
    projects = Projects(index)
    item = checkpoint(summary="Multi-line\nproject summary")
    saved = projects.save(item, apply=True)
    again = projects.save(item, apply=True)
    context = projects.context(item.project)
    note = index.get(saved["note_id"])
    path = saved["path"]
    lines = (index.settings.vault / path).read_text().splitlines()
    start = lines.index("---", 1) + 2
    expected = f"{path}:L{start}-L{len(lines)}"
    assert note["body_start_line"] == context["body_start_line"] == start
    assert lines[start - 1 :] == note["text"].splitlines()
    for result in (saved, again, context, note):
        assert result["citation"] == expected
    for result in (saved, again):
        assert path in result["message"]
    assert expected in context["markdown"]
    assert "Use SQLite" in lines[start - 1 + note["text"].splitlines().index("- Use SQLite")]


def test_note_without_frontmatter_starts_on_first_line(index):
    (index.settings.vault / "Note.md").write_bytes(b"# Plain\r\nHello")
    result = index.get("Note.md")
    assert result["body_start_line"] == 1
    assert result["citation"] == "Note.md:L1-L2"
