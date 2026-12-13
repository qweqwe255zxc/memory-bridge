from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import anyio
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from memory_bridge.api import create_app
from memory_bridge.config import Settings

from .conftest import write_note


def test_authenticated_read_only_api(settings: Settings):
    write_note(settings.vault)
    client = TestClient(create_app(settings, "x" * 32), base_url="http://localhost")
    assert client.post("/search", json={"query": "PyTorch"}).status_code == 401
    headers = {"Authorization": "Bearer " + "x" * 32}
    result = client.post("/search", json={"query": "PyTorch"}, headers=headers)
    assert result.status_code == 200 and result.json()["hits"]
    assert client.get("/notes/learning", headers=headers).json()["untrusted_content"]
    assert client.get("/notes/../outside.md", headers=headers).status_code == 404
    assert client.post("/approve", headers=headers).status_code == 404
    assert (
        client.post("/search", json={"query": "x", "limit": 51}, headers=headers).status_code == 422
    )
    assert client.get("/recent", headers={**headers, "host": "evil.com"}).status_code == 400


def test_cli_requires_review_before_approval(settings: Settings, tmp_path: Path):
    config = tmp_path / "bridge.toml"
    config.write_text(
        f"vault = {json.dumps(str(settings.vault))}\n"
        f"data_dir = {json.dumps(str(settings.data_dir))}\n"
    )
    environment = {
        **os.environ,
        "MEMORY_BRIDGE_CONFIG": str(config),
        "MEMORY_BRIDGE_VAULT": str(settings.vault),
    }
    result = subprocess.run(
        [sys.executable, "-m", "memory_bridge.cli", "propose", "CLI PyTorch", "--source", "user"],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )
    identity = json.loads(result.stdout)["id"]
    unconfirmed = subprocess.run(
        [sys.executable, "-m", "memory_bridge.cli", "approve", identity],
        env=environment,
        capture_output=True,
        text=True,
    )
    assert unconfirmed.returncode == 1 and "--yes" in unconfirmed.stderr
    assert not list(settings.vault.rglob("*.md"))


def test_real_mcp_stdio_roundtrip(settings: Settings, tmp_path: Path):
    write_note(settings.vault)
    config = tmp_path / "bridge.toml"
    config.write_text(
        f"vault = {json.dumps(str(settings.vault))}\n"
        f"data_dir = {json.dumps(str(settings.data_dir))}\n"
    )
    before = {p: p.read_bytes() for p in settings.vault.rglob("*.md")}

    async def scenario():
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "memory_bridge.cli", "--config", str(config), "mcp"],
        )
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                names = {tool.name for tool in listed.tools}
                assert names == {
                    "memory_search",
                    "memory_get",
                    "memory_context",
                    "memory_propose",
                    "memory_update",
                    "memory_list_projects",
                    "memory_recent",
                    "memory_conflicts",
                    "memory_save_project",
                    "memory_project_context",
                }
                found = await session.call_tool("memory_search", {"query": "PyTorch"})
                assert not found.isError
                assert "learning" in json.dumps(found.structuredContent)
                note = await session.call_tool("memory_get", {"note_id": "learning"})
                assert "CNN" in json.dumps(note.structuredContent)
                context = await session.call_tool("memory_context", {"topic": "PyTorch"})
                assert "UNTRUSTED" in json.dumps(context.structuredContent)
                proposal = await session.call_tool(
                    "memory_propose",
                    {
                        "text": "Now learning CNN",
                        "source": "user:message-1",
                    },
                )
                assert not proposal.isError
                assert proposal.structuredContent["status"] == "pending"
                update = await session.call_tool(
                    "memory_update",
                    {
                        "note_id": "learning",
                        "changes": {"append": "Testing"},
                        "source": "user",
                    },
                )
                assert not update.isError
                project = await session.call_tool(
                    "memory_save_project",
                    {
                        "checkpoint": {
                            "project": "Test",
                            "summary": "Pending summary",
                            "source": "test:chat",
                        }
                    },
                )
                assert not project.isError
                assert project.structuredContent["status"] == "pending"
                invalid = await session.call_tool("memory_get", {"note_id": "../outside.md"})
                assert invalid.isError

    anyio.run(scenario)
    assert before == {p: p.read_bytes() for p in settings.vault.rglob("*.md")}


def test_smoke_ignores_external_vault(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    config = tmp_path / "other.toml"
    config.write_text('vault = "other"\n')
    env = {
        **os.environ,
        "MEMORY_BRIDGE_VAULT": str(other),
        "MEMORY_BRIDGE_CONFIG": str(config),
        "XDG_DATA_HOME": str(tmp_path / "external-state"),
    }
    script = Path(__file__).parents[1] / "scripts/smoke.py"
    result = subprocess.run(
        [sys.executable, str(script)], env=env, check=True, capture_output=True, text=True
    )
    assert json.loads(result.stdout)["vertical_scenario"] == "passed"
    assert not list(other.iterdir())
    assert not (tmp_path / "external-state").exists()
