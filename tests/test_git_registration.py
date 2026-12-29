from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

from memory_bridge import git_bindings
from memory_bridge.cli import parser, run
from memory_bridge.config import load_settings
from memory_bridge.index import MemoryIndex
from memory_bridge.personal.service import Personal
from memory_bridge.projects import ProjectCheckpoint, Projects
from memory_bridge.proposals import Proposals

from .test_projects import call, project_server


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "Пример с пробелом "
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
    return root


@pytest.fixture
def config(tmp_path, settings):
    file = tmp_path / "settings.toml"
    file.write_text('vault = "vault"\ndata_dir = "data"\nlanguage = "ru"\n')
    return file


def registration(root):
    return ProjectCheckpoint(
        project="Demo", kind="registration", summary="Demo", source="test", artifacts=[str(root)]
    )


def test_git_registration_requires_consent_and_survives_restart(index, repo):
    projects = Projects(index)
    item = registration(repo)
    result = projects.save(item, apply=True)
    assert result["status"] == "saved" and "git" not in result
    assert "git" not in projects.context("Demo")
    assert projects.list()[0]["checkpoints"] == 0
    offer = result["git_offer"]
    assert Path(offer["root"]) == repo.resolve()
    assert projects.save(item, apply=True)["git_offer"] == offer
    assert offer["id"] not in (index.settings.vault / result["path"]).read_text()
    git_bindings.decide(index.settings, offer["id"], True)
    reopened = Projects(MemoryIndex(index.settings))
    assert "git_offer" not in reopened.save(item, apply=True)
    assert reopened.context("demo")["git"]["current"]["branch"] == "main"
    assert reopened.save(item.model_copy(update={"kind": "session"}), apply=True)["git"]
    with pytest.raises(ValueError):
        git_bindings.decide(index.settings, offer["id"], True)
    git_bindings.forget(index.settings, "DEMO")
    assert "git" not in projects.context("Demo")


def test_git_registration_decline_and_pending_approval(index, repo):
    projects = Projects(index)
    item = registration(repo)
    pending = projects.save(item)
    assert pending["status"] == "pending" and "git_offer" not in pending
    assert not (index.data / "git-bindings.sqlite3").exists()
    applied = Proposals(index).approve(pending["proposal_id"])
    offer_id = applied["git_offer"]["id"]
    git_bindings.decide(index.settings, offer_id, False)
    assert "git_offer" not in projects.save(item, apply=True)
    assert "git" not in projects.context("Demo")
    with pytest.raises(ValueError):
        git_bindings.decide(index.settings, offer_id, True)


def test_no_question_for_non_git_or_nested_folder_or_session(index, repo, monkeypatch):
    projects = Projects(index)
    nested = repo / "subdirectory"
    nested.mkdir()
    monkeypatch.setattr("memory_bridge.git_context._git", lambda *_: pytest.fail("Git called"))
    for path in [index.settings.vault, nested, repo / "missing", "https://example.com/"]:
        assert "git_offer" not in projects.save(registration(path), apply=True)
    session = registration(repo).model_copy(update={"kind": "session"})
    assert "git_offer" not in projects.save(session, apply=True)
    assert not (index.data / "git-bindings.sqlite3").exists()


def test_explicit_config_precedes_registration(config, repo, monkeypatch):
    with config.open("a") as stream:
        stream.write('[git_repositories]\n"DEMO" = "elsewhere"\n')
    settings = load_settings(config)
    monkeypatch.setattr("memory_bridge.git_context._git", lambda *_: pytest.fail("Git called"))
    assert "git_offer" not in Projects(MemoryIndex(settings)).save(registration(repo), apply=True)
    assert git_bindings.repository(settings, "Demo") == (config.parent / "elsewhere").resolve()


def test_cannot_redirect_pending_offer(index, repo, tmp_path):
    projects = Projects(index)
    result = projects.save(registration(repo), apply=True)
    other = tmp_path / "different"
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    second = projects.save(registration(other), apply=True)
    assert "git_offer" not in second and second["warnings"]
    repo.rename(tmp_path / "moved")
    repo.symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError):
        git_bindings.decide(index.settings, result["git_offer"]["id"], True)
    assert "git" not in projects.context("Demo")


def test_personal_project_new_card_only(index, repo):
    app = Personal(index)
    fields = dict(title="Demo", project="Demo", roots=[str(repo)], status="Active")
    saved = app.record("project", "demo", fields, "test")
    assert saved["git_offer"]["root"] == str(repo.resolve())
    assert "git_offer" not in app.record(
        "project", "demo", {"last": "Next"}, "test", saved["digest"]
    )
    git_bindings.decide(index.settings, saved["git_offer"]["id"], True)
    assert "git" in Projects(index).context("Demo")


@pytest.mark.parametrize("reply,enabled", [("да", True), ("нет", False), ("", False)])
def test_cli_prompt_only_on_registration(config, repo, monkeypatch, capsys, reply, enabled):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda: reply)
    args = [
        "--config",
        str(config),
        "project",
        "register",
        "Demo",
        "--workspace",
        str(repo),
        "--apply",
    ]
    assert run(parser().parse_args(args)) == 0
    output = capsys.readouterr()
    assert "Включить интеграцию?" in output.err
    assert json.loads(output.out)["git_enabled"] is enabled
    assert run(parser().parse_args(args)) == 0
    assert not capsys.readouterr().err


def test_registry_noninteractive_returns_question_and_ignores_piped_yes(config, repo):
    registry = config.parent / "projects.json"
    registry.write_text(json.dumps([{"name": "Demo", "path": str(repo), "project_id": "1"}]))
    command = [
        sys.executable,
        "scripts/register_projects.py",
        str(registry),
        "--config",
        str(config),
    ]
    preview = json.loads(subprocess.check_output(command))[0]
    assert preview["status"] == "preview" and "git_offer" not in preview
    saved = json.loads(subprocess.check_output([*command, "--apply"], input=b"yes\n"))[0]
    settings = load_settings(config)
    assert git_bindings.repository(settings, "Demo") is None
    cli = [sys.executable, "-m", "memory_bridge.cli", "--config", str(config), "project"]
    answer = subprocess.check_output([*cli, "git-decision", saved["git_offer"]["id"], "--enable"])
    assert json.loads(answer)["git_enabled"]
    assert git_bindings.repository(settings, "Demo") == repo.resolve()


@pytest.mark.parametrize("action", ["accept", "decline", "cancel"])
def test_mcp_native_git_question(config, repo, action):
    questions = []

    async def answer(ctx, params):
        questions.append(params.message)
        return types.ElicitResult(
            action=action, content={"enable": True} if action == "accept" else None
        )

    async def scenario():
        server = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "memory_bridge.cli",
                "--config",
                str(config),
                "mcp",
                "--allow-project-writes",
            ],
        )
        async with (
            stdio_client(server) as streams,
            ClientSession(*streams, elicitation_callback=answer) as client,
        ):
            await client.initialize()
            result = await call(
                client, "memory_save_project", checkpoint=registration(repo).model_dump()
            )
            assert result["git_enabled"] is (action == "accept")
            assert "git_offer" not in result
            context = await call(client, "memory_project_context", project="Demo")
            assert ("git" in context) is (action == "accept")

    anyio.run(scenario)
    assert len(questions) == 1 and "Включить интеграцию?" in questions[0]


def test_mcp_chat_choice_needs_explicit_reply_and_writable_mode(config, repo):
    async def scenario():
        async with project_server(config, "--allow-project-writes") as client:
            result = await call(
                client, "memory_save_project", checkpoint=registration(repo).model_dump()
            )
            offer = result["git_offer"]
            assert "memory_git_decision" in offer["instruction"]
            assert "git" not in await call(client, "memory_project_context", project="Demo")
        for flags in [(), ("--read-only", "--allow-project-writes")]:
            async with project_server(config, *flags) as client:
                assert "memory_git_decision" not in {
                    t.name for t in (await client.list_tools()).tools
                }
        async with project_server(config, "--allow-project-writes") as client:
            decision = await call(client, "memory_git_decision", offer_id=offer["id"], enable=True)
            assert decision["git_enabled"]
            assert "git" in await call(client, "memory_project_context", project="Demo")

    anyio.run(scenario)


def test_moved_repository_preserves_registration_receipt(index, repo):
    receipt = Projects(index).save(registration(repo), apply=True)
    repo.rename(repo.with_name("moved"))
    answer = git_bindings.answer_offer(index.settings, receipt, True)
    assert answer["status"] == "saved" and answer["warnings"]
    assert (index.settings.vault / answer["path"]).is_file()
    assert "git" not in Projects(index).context("Demo")


def test_corrupt_choices_do_not_block_project_memory(index, repo):
    projects = Projects(index)
    (index.data / "git-bindings.sqlite3").write_bytes(b"damaged")
    result = projects.save(registration(repo), apply=True)
    assert result["status"] == "saved" and result["warnings"]
    item = registration(repo).model_copy(update={"kind": "session"})
    assert projects.save(item, apply=True)["warnings"]
    context = projects.context("Demo")
    assert context["warnings"] and "git" not in context


def test_multiple_repositories_require_manual_selection(index, repo, tmp_path):
    other = tmp_path / "another"
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    item = registration(repo).model_copy(update={"artifacts": [str(repo), str(other)]})
    result = Projects(index).save(item, apply=True)
    assert "git_offer" not in result and result["warnings"]
    assert git_bindings.repository(index.settings, "Demo") is None


def test_unicode_git_binding_survives_legacy_spelling(index, repo):
    settings = index.settings
    projects = Projects(index)
    item = registration(repo).model_copy(update={"project": "Мой"})
    offer = projects.save(item, apply=True)["git_offer"]
    git_bindings.decide(settings, offer["id"], True)
    db = sqlite3.connect(index.data / "git-bindings.sqlite3")
    try:
        with db:
            db.execute("UPDATE bindings SET project=?", ("мои\u0306",))
    finally:
        db.close()
    assert git_bindings.repository(settings, "Мой") == repo.resolve()
    alternate = item.model_copy(update={"project": "Мои\u0306"})
    assert "git_offer" not in projects.save(alternate, apply=True)
    assert projects.save(alternate.model_copy(update={"kind": "session"}), apply=True)["git"]
    assert projects.context("Мой")["git"]["current"]["branch"] == "main"
    git_bindings.forget(settings, "Мой")
    assert git_bindings.repository(settings, "Мои\u0306") is None


def test_unicode_config_aliases_are_ambiguous(config):
    with config.open("a") as stream:
        stream.write('[git_repositories]\n"Мой" = "."\n"Мои\u0306" = "elsewhere"\n')
    with pytest.raises(ValueError, match="distinct"):
        load_settings(config)


def test_conflicting_legacy_git_choices_require_reset(index, repo):
    settings = index.settings
    offer = git_bindings.registration_offer(settings, "Мой", [str(repo)])["git_offer"]
    db = sqlite3.connect(index.data / "git-bindings.sqlite3")
    try:
        with db:
            db.execute(
                "INSERT INTO bindings(project,root,enabled) VALUES(?,?,1)",
                ("мои\u0306", str(repo)),
            )
    finally:
        db.close()
    warnings = []
    assert git_bindings.repository(settings, "Мои\u0306", warnings=warnings) is None
    assert warnings
    with pytest.raises(ValueError, match="Ambiguous"):
        git_bindings.decide(settings, offer["id"], True)
    git_bindings.forget(settings, "Мой")
    new = git_bindings.registration_offer(settings, "Мои\u0306", [str(repo)])
    assert new["git_offer"]["id"] != offer["id"]
    assert git_bindings.repository(settings, "Мой") is None
