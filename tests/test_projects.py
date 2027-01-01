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
from memory_bridge.proposals import Changes, Proposals
from memory_bridge.vault import VaultError

from .conftest import write_project_note


def checkpoint(project: str = "Library", summary: str = "Started the catalog editor"):
    return ProjectCheckpoint(
        project=project,
        summary=summary,
        goal="Build a searchable library",
        completed=["Catalog editor skeleton"],
        decisions=["Use SQLite"],
        blockers=["No CSV import yet"],
        next_steps=["Implement CSV import"],
        artifacts=["/path/to/library"],
        unconfirmed=["Consider barcode lookup"],
        source="codex:important-chat-1",
    )


def test_project_save_defaults_to_proposal(index: MemoryIndex):
    result = Projects(index).save(checkpoint())
    assert result["status"] == "pending"
    assert not list(index.settings.vault.rglob("*.md"))
    Proposals(index).approve(result["proposal_id"])
    assert Projects(index).list()[0]["project"] == "Library"


def test_registration_is_not_counted_as_a_saved_chat(index: MemoryIndex):
    projects = Projects(index)
    registration = checkpoint().model_copy(update={"kind": "registration"})
    projects.save(registration, apply=True)
    assert projects.list()[0]["checkpoints"] == 0
    projects.save(checkpoint(summary="First actual session"), apply=True)
    assert projects.list()[0]["checkpoints"] == 1
    assert "First actual session" in projects.context("Library")["markdown"]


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
    assert note.metadata["project"] == "Library"
    assert note.metadata["source"] == "codex:important-chat-1"
    assert "Decisions" in note.text and "Unconfirmed ideas" in note.text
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
    projects.save(checkpoint("Garden", "Check the watering schedule"), apply=True)
    latest = projects.save(checkpoint(summary="CSV import now implemented"), apply=True)
    context = projects.context("library")
    assert context["latest_note_id"] == latest["note_id"]
    assert "CSV import now implemented" in context["markdown"]
    assert "watering" not in context["markdown"]
    assert context["history"][0]["note_id"] == first["note_id"]
    listing = projects.list()
    assert len(listing) == 2
    assert next(p for p in listing if p["project"] == "Library")["checkpoints"] == 2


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
        projects.context("Library")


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
    assert project_identity("Library") == project_identity("library")
    assert project_identity("книга+") != project_identity("книга#")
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
        [*args, "context", "Library"],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "catalog editor" in json.loads(result.stdout)["markdown"]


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


@pytest.mark.parametrize("status", ["archived", "outdated"])
def test_retired_checkpoint_never_becomes_current(index: MemoryIndex, status: str):
    projects = Projects(index)
    old = projects.save(checkpoint(summary="Obsolete"), apply=True)
    current = projects.save(checkpoint(summary="Current"), apply=True)
    state = Proposals(index)
    proposal = state.update(old["note_id"], Changes(status=status), "test")
    state.approve(proposal["id"])
    context = projects.context("Library")
    assert context["latest_note_id"] == current["note_id"]
    assert projects.list()[0]["summary"] == "Current"
    assert index.get(old["note_id"])["metadata"]["status"] == status

    state.approve(state.update(current["note_id"], Changes(status=status), "test")["id"])
    with pytest.raises(VaultError):
        projects.context("Library")


def test_multiline_checkpoint_separator_roundtrip(index: MemoryIndex):
    projects = Projects(index)
    item = checkpoint(summary="Готово\n\n---\n\nЧто дальше")
    saved = projects.save(item, apply=True)
    assert projects.save(item, apply=True)["duplicate"]
    assert not index.sync().warnings
    assert projects.list()[0]["summary"] == item.summary
    assert item.summary in index.get(saved["note_id"])["text"]


@pytest.mark.parametrize("damage", ["---\ntags: 123\n---\nSensitive detail", "", "Lost header"])
def test_corrupt_session_warns_only_affected_project(index: MemoryIndex, damage: str):
    projects = Projects(index)
    earlier = projects.save(checkpoint(), apply=True)
    latest = projects.save(checkpoint(summary="Newer"), apply=True)
    projects.save(checkpoint("Garden"), apply=True)
    path = index.settings.vault / latest["path"]
    original = path.read_text()
    path.write_text(damage)
    result = projects.context("Library")
    assert result["latest_note_id"] == earlier["note_id"]
    assert result["warnings"] and "doctor" in result["markdown"]
    assert path.name not in str(result) and "Sensitive detail" not in str(result)
    assert not projects.context("Garden")["warnings"]
    assert next(p for p in projects.list() if p["project"] == "Library")["warnings"]
    path.write_text(original)
    assert not projects.context("Library")["warnings"]
    assert projects.context("Library")["latest_note_id"] == latest["note_id"]


@pytest.mark.parametrize("status", ["archived", "outdated"])
def test_resaving_retired_checkpoint_preserves_archive(index, status):
    projects = Projects(index)
    state = Proposals(index)
    saved = projects.save(checkpoint(), apply=True)
    for _ in range(2):
        change = state.update(saved["note_id"], Changes(status=status), "test")
        state.approve(change["id"])
        archived = index.settings.vault / saved["path"]
        before = archived.read_bytes()
        pending = projects.save(checkpoint())
        assert pending["status"] == "pending"
        saved = projects.save(checkpoint(), apply=True)
        assert not saved["duplicate"] and saved["note_id"] == pending["proposal_id"]
        assert archived.read_bytes() == before
        assert projects.context("Library")["latest_note_id"] == saved["note_id"]
        retry = projects.save(checkpoint(), apply=True)
        assert retry["duplicate"] and retry["path"] == saved["path"]
    assert projects.list()[0]["checkpoints"] == 1
    assert projects.list(include_archived=True)[0]["checkpoints"] == 3


def test_registration_does_not_replace_session_summary(index):
    projects = Projects(index)
    first = projects.save(checkpoint(), apply=True)
    projects.save(
        checkpoint(summary="Registered").model_copy(update={"kind": "registration"}), apply=True
    )
    item = projects.list()[0]
    assert item["summary"] == checkpoint().summary
    assert item["path"] == first["path"]
    assert item["note_id"] == projects.context("Library")["latest_note_id"]
    assert item["notes"] == 2 and item["checkpoints"] == 1


def test_checkpoint_order_uses_instant_across_timezones(index):
    projects = Projects(index)
    for summary, stamp in [
        ("older", "2026-12-29T15:00:00+03:00"),
        ("newer", "2026-12-29T13:00:00Z"),
        ("undated", "unknown"),
    ]:
        result = projects.save(checkpoint(summary=summary), apply=True)
        file = index.settings.vault / result["path"]
        lines = file.read_text().splitlines(keepends=True)
        file.write_text(
            "".join(
                f"updated: '{stamp}'\n" if line.startswith("updated:") else line for line in lines
            )
        )
    assert projects.list()[0]["summary"] == "newer"
    assert "newer" in projects.context("Library")["markdown"]
    assert [r["metadata"]["project_summary"] for r in index.recent()] == [
        "newer",
        "older",
        "undated",
    ]


def test_unicode_project_history_includes_preexisting_variants(index):
    projects = Projects(index)
    a = projects.save(checkpoint("Мой", "first"), apply=True)
    b = projects.save(checkpoint("Мои\u0306", "second"), apply=True)
    file = index.settings.vault / b["path"]
    file.write_text(file.read_text().replace("project: Мой", "project: Мои\u0306"))
    for name in ("Мой", "Мои\u0306", a["project_id"]):
        context = projects.context(name)
        assert context["latest_note_id"] == b["note_id"]
        assert context["history"][0]["note_id"] == a["note_id"]


def test_checkpoint_age_threshold_is_elapsed_time_in_utc():
    from datetime import UTC, datetime

    from memory_bridge.models import SyncReport

    now = datetime(2026, 12, 31, 12, tzinfo=UTC)
    report = SyncReport()

    def warnings(stamp, kind="project-checkpoint"):
        return report.project_warnings("demo", {"type": kind, "updated": stamp}, 14, now=now)

    assert not warnings("2026-12-17T15:00:01+03:00")
    assert "14 days" in warnings("2026-12-17T15:00:00+03:00")[0]
    assert "2026-12-17" in warnings("2026-12-17T12:00:00Z")[0]
    assert "unknown" in warnings("invalid")[0]
    assert "future" in warnings("2027-01-02")[0]
    assert not warnings("2020-01-01", "project-registration")
    assert not warnings("2020-01-01", "project")
    assert not report.project_warnings("demo", None, 14, now=now)


def test_stale_session_warnings_on_resume_topic_and_list(settings):
    from datetime import UTC, datetime, timedelta

    index = MemoryIndex(settings)
    projects = Projects(index)
    old = projects.save(checkpoint(), apply=True)
    path = settings.vault / old["path"]
    stamp = (datetime.now(UTC) - timedelta(days=20)).isoformat()
    path.write_text(
        "".join(
            f"updated: '{stamp}'\n" if line.startswith("updated:") else line
            for line in path.read_text().splitlines(keepends=True)
        )
    )
    projects.save(checkpoint().model_copy(update={"kind": "registration"}), apply=True)
    full = projects.context("Library")
    warning = full["warnings"][0]
    assert "20 days" in warning and warning in full["markdown"]
    assert projects.list()[0]["warnings"] == [warning]
    for params in ({"compact": True}, {"topic": "SQLite"}):
        result = projects.context("Library", token_budget=512, **params)
        assert result["warnings"] == [warning] and result["sources"]
        assert len(json.dumps(result, ensure_ascii=False, indent=2).encode()) + 1 <= 512
    assert not Projects(
        MemoryIndex(settings.model_copy(update={"project_stale_days": 21}))
    ).context("Library")["warnings"]
    projects.save(checkpoint(summary="Newer"), apply=True)
    assert not projects.context("Library", compact=True)["warnings"]
    assert not projects.list()[0]["warnings"]


def test_custom_project_id_is_reused_for_name_only_note(index):
    write_project_note(
        index, "02_Projects/Demo.md", "See [[Manual]]", type="project", project_id="legacy"
    )
    write_project_note(index, "02_Projects/legacy/Manual.md", "Storage rules")
    projects = Projects(index)
    assert len(projects.context("Demo", compact=True)["sources"]) == 2
    assert projects.context("Demo")["path"] == "02_Projects/Demo.md"
    assert projects.save(checkpoint("Demo"), apply=True)["project_id"] == "legacy"
    assert projects.list()[0]["notes"] == 3
    assert projects.context("legacy")["project"] == "Demo"

    write_project_note(
        index, "02_Projects/Other.md", "Different", type="project", project_id="other"
    )
    with pytest.raises(ValueError, match="Ambiguous"):
        projects.save(checkpoint("Demo", "More progress"), apply=True)


@pytest.mark.parametrize("metadata", ["", "---\nproject: null\n---\n"])
def test_plain_folder_note_is_not_a_separate_project(index, metadata):
    projects = Projects(index)
    item = projects.save(checkpoint("Demo", "See [[Manual]]"), apply=True)
    path = f"02_Projects/{item['project_id']}/Manual.md"
    (index.settings.vault / path).write_text(metadata + "Storage rules\n", encoding="utf-8")
    assert path in str(projects.context("Demo", compact=True))
    (entry,) = projects.list()
    assert entry["project"] == "Demo" and entry["notes"] == 2
    assert projects.context("Demo")["latest_note_id"] == item["note_id"]


def test_custom_project_id_with_two_owners_never_combines_sessions(index):
    for name in ("One", "Two"):
        write_project_note(index, f"02_Projects/{name}.md", name, project=name, project_id="shared")
    projects = Projects(index)
    for compact in (False, True):
        with pytest.raises(VaultError, match="Ambiguous"):
            projects.context("shared", compact=compact)
    with pytest.raises(ValueError, match="Ambiguous"):
        projects.save(checkpoint("One"), apply=True)
    assert not list(index.settings.vault.rglob("Sessions"))
