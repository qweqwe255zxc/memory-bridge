from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest


def installer():
    path = Path(__file__).parents[1] / "scripts/install_codex.py"
    spec = importlib.util.spec_from_file_location("install_codex", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_codex_install_preserves_existing_settings_and_is_idempotent(tmp_path: Path, monkeypatch):
    module = installer()
    home = tmp_path / "home"
    codex = tmp_path / "custom profile"
    codex.mkdir(parents=True)
    config = codex / "config.toml"
    config.write_text('[mcp_servers.existing]\ncommand = "existing-server"\n')
    instructions = codex / "AGENTS.md"
    instructions.write_text("User's existing global instructions.\n")
    connection = tmp_path / "bridge.toml"
    connection.write_text('vault = "test"\n')

    def register(args, **kwargs):
        assert kwargs["env"]["CODEX_HOME"] == str(codex.resolve())
        assert Path(args[5]) == Path(sys.prefix) / "bin/memory"
        assert not (home / ".codex").exists()
        assert args[1:4] == ["mcp", "add", "memory-bridge"]
        with config.open("a") as stream:
            stream.write("\n[mcp_servers.memory-bridge]\n")
            stream.write(f"command = {json.dumps(args[5])}\n")
            stream.write(f"args = {json.dumps(args[6:])}\n")

    monkeypatch.setattr(module.subprocess, "run", register)
    result = module.install(home, sys.executable, connection, apply=True, codex_home=codex)
    assert result["status"] == "installed"
    assert "existing-server" in config.read_text()
    assert instructions.read_text().startswith("User's existing global instructions.")
    module.install(home, sys.executable, connection, apply=True, codex_home=codex)
    assert instructions.read_text().count(module.MARKER_START) == 1
    assert config.read_text().count("[mcp_servers.memory-bridge]") == 1
    skill = (home / ".agents/skills/memory-bridge/SKILL.md").read_text()
    assert 'memory_project_context(project="X", compact=true)' in skill
    assert 'memory_project_context(project="X", topic=' in skill
    assert 'project context "Project name" --compact' in skill
    assert "no_match" in skill and "warnings" in skill
    assert "`updates`" in skill and "`unconfirmed`" in skill
    assert "memory_project_context(compact=true)" in instructions.read_text()


def test_codex_install_preview_does_not_write(tmp_path: Path):
    module = installer()
    home = tmp_path / "home"
    result = module.install(home, "codex", tmp_path / "bridge.toml")
    assert result["status"] == "preview"
    assert not home.exists()


def test_codex_install_refuses_other_server(tmp_path: Path):
    module = installer()
    home = tmp_path / "home"
    (home / ".codex").mkdir(parents=True)
    (home / ".codex/config.toml").write_text(
        '[mcp_servers.memory-bridge]\ncommand = "different-server"\n'
    )
    with pytest.raises(ValueError, match="different"):
        module.install(home, "codex", tmp_path / "bridge.toml", apply=True)


def test_skill_cli_fallback_binds_to_its_vault(settings, tmp_path: Path):
    from memory_bridge.index import MemoryIndex
    from memory_bridge.projects import ProjectCheckpoint, Projects

    root = Path(__file__).parents[1]
    config = tmp_path / "bridge.toml"
    config.write_text(
        f"vault = {json.dumps(str(settings.vault))}\n"
        f"data_dir = {json.dumps(str(settings.data_dir))}\n"
    )
    skill = tmp_path / "skill"
    (skill / "scripts").mkdir(parents=True)
    runner = skill / "scripts/memory.py"
    runner.write_text((root / "integrations/codex/skill/scripts/memory.py").read_text())
    (skill / "connection.json").write_text(
        json.dumps(
            {
                "root": str(root),
                "command": str(Path(sys.prefix) / "bin/memory"),
                "config": str(config),
            }
        )
    )
    import os

    env = {**os.environ, "MEMORY_BRIDGE_VAULT": "/not/the/bound/vault"}
    result = subprocess.run(
        [sys.executable, str(runner), "project", "list"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout) == []
    projects = Projects(MemoryIndex(settings))
    saved = projects.save(
        ProjectCheckpoint(project="Demo", summary="Catalog", source="test"), apply=True
    )
    command = [sys.executable, str(runner), "project", "context", "Demo"]
    compact = json.loads(subprocess.check_output([*command, "--compact"], env=env))
    assert "history" not in compact and "markdown" not in compact
    assert compact["sources"][0]["citation"] == saved["citation"]
    focused = json.loads(subprocess.check_output([*command, "--topic", "absent"], env=env))
    assert focused["no_match"] and focused["sources"] == []


def test_missing_executable_stops_before_registration(tmp_path, monkeypatch):
    module = installer()
    config = tmp_path / "bridge.toml"
    config.write_text('vault = "test"')
    monkeypatch.setattr(module.sys, "prefix", str(tmp_path / "empty"))
    with pytest.raises(ValueError, match="Missing executable.*uv sync"):
        module.install(tmp_path / "home", "codex", config, apply=True)
    assert not (tmp_path / "home").exists()


def test_setup_in_clean_directory(tmp_path, monkeypatch):
    module = installer()
    home = tmp_path / "home"
    config = tmp_path / "memory-bridge.toml"
    profile = tmp_path / "отдельный профиль "
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    for name in ("MEMORY_BRIDGE_VAULT", "MEMORY_BRIDGE_CONFIG"):
        monkeypatch.delenv(name, raising=False)

    def register(args, **kwargs):
        assert kwargs["env"]["CODEX_HOME"] == str(profile.resolve())
        (profile / "config.toml").write_text(
            f"[mcp_servers.memory-bridge]\ncommand={json.dumps(args[5])}\n"
            f"args={json.dumps(args[6:])}\n"
        )

    monkeypatch.setattr(module.subprocess, "run", register)
    result = module.install(home, sys.executable, config, setup=True, codex_home=profile)
    assert result["status"] == "installed"
    vault = Path(result["vault"])
    assert vault == tmp_path / "MemoryVault" and (vault / "02_Projects").is_dir()
    assert list((tmp_path / "data").rglob("index.sqlite3"))
    original = config.read_bytes()
    (vault / "test.md").write_text("# Test")
    assert result == module.install(home, sys.executable, config, setup=True, codex_home=profile)
    assert original == config.read_bytes() and (vault / "test.md").read_text() == "# Test"
    assert (profile / "AGENTS.md").read_text().count(module.MARKER_START) == 1


def test_setup_refuses_ambiguous_vault_before_writing(tmp_path, monkeypatch):
    module = installer()
    config = tmp_path / "memory-bridge.toml"
    home = tmp_path / "home"
    vault = tmp_path / "MemoryVault"
    vault.mkdir()
    original = vault / "existing.md"
    original.write_text("unchanged")
    monkeypatch.setenv("MEMORY_BRIDGE_VAULT", str(vault))
    with pytest.raises(ValueError, match="Unset"):
        module.install(home, sys.executable, config, setup=True)
    monkeypatch.delenv("MEMORY_BRIDGE_VAULT")
    monkeypatch.delenv("MEMORY_BRIDGE_CONFIG", raising=False)
    with pytest.raises(ValueError, match="not empty"):
        module.install(home, sys.executable, config, setup=True)
    assert not config.exists() and not home.exists()
    assert list(vault.iterdir()) == [original] and original.read_text() == "unchanged"


def test_setup_requires_codex_before_writing(tmp_path):
    module = installer()
    with pytest.raises(ValueError, match="Codex CLI missing"):
        module.install(tmp_path / "home", None, tmp_path / "bridge.toml", setup=True)
    assert not list(tmp_path.iterdir())


def test_setup_preserves_different_skill_binding(tmp_path):
    module = installer()
    config = tmp_path / "bridge.toml"
    home = tmp_path / "home"
    binding = home / ".agents/skills/memory-bridge/connection.json"
    binding.parent.mkdir(parents=True)
    binding.write_text('{"config": "other.toml"}')
    with pytest.raises(ValueError, match="different binding"):
        module.install(home, sys.executable, config, setup=True)
    assert binding.read_text() == '{"config": "other.toml"}'
    assert not config.exists() and not (home / ".codex").exists()
