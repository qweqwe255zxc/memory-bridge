import json
import re
import sys
from pathlib import Path

import anyio
import pytest
import yaml
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from memory_bridge.backup import Backups
from memory_bridge.index import MemoryIndex
from memory_bridge.personal.forma import analyze
from memory_bridge.personal.service import Personal
from memory_bridge.personal.views import dashboard
from memory_bridge.projects import ProjectCheckpoint, Projects


@pytest.fixture
def os_app(index):
    return Personal(index)


def put(app, kind, key, **fields):
    return app.record(kind, key, dict(title=key, area="Учёба", **fields), "test")


def test_revision(os_app):
    x = put(os_app, "decision", "one", basis="решение", reason="дата")
    assert put(os_app, "decision", "one", basis="решение", reason="дата")["duplicate"]
    with pytest.raises(ValueError):
        os_app.record("decision", "one", {"reason": "иная"}, "test")
    raw = os_app.vault._read(x["path"])
    y = os_app.record("decision", "one", {"reason": "иная"}, "test", x["digest"])
    assert y["digest"] != x["digest"]
    row = os_app.query("history", key="one")
    assert len(row["versions"]) == 1
    assert os_app.vault._read(row["versions"][0]).endswith(raw)
    assert os_app.index.sync().excluded == 1
    with pytest.raises(ValueError):
        os_app.record("decision", "one", {"reason": "другая"}, "test", x["digest"])


def test_manual_tail_and_privacy(os_app):
    x = put(os_app, "goal", "goal", progress="нет")
    path = os_app.vault.root / x["path"]
    path.write_text(path.read_text() + "\nДополнение\n")
    with pytest.raises(ValueError):
        os_app.record("goal", "goal", {"progress": "да"}, "test", x["digest"])
    y = os_app.query("get", key="goal")["record"]
    os_app.record("goal", "goal", {"progress": "да"}, "test", y["digest"])
    assert path.read_text().endswith("Дополнение\n")
    path.write_text(path.read_text().replace("sensitivity: personal", "sensitivity: private"))
    assert not os_app.query("goals")["items"]
    with pytest.raises(ValueError):
        put(os_app, "goal", "goal", progress="новая")


@pytest.mark.parametrize(
    "data",
    [
        {"text": "password=not-a-real-password"},
        {"text": "Bearer synthetic-only-00000"},
        {"private": True},
        {"memory_bridge": "exclude"},
        {"source": "other"},
        {"text": "![x](https://example.test/1)"},
    ],
)
def test_bad(os_app, data):
    with pytest.raises(ValueError):
        put(os_app, "profile", "secret", **data)
    assert not os_app.vault.paths()


def test_no_traversal(os_app):
    with pytest.raises(ValueError):
        put(os_app, "task", "../no")
    with pytest.raises(ValueError):
        put(os_app, "decision", "test", basis="гипотеза", reason="так")
    with pytest.raises(ValueError):
        put(os_app, "finance", "bad", category="расход", day="2026-01-02")
    with pytest.raises(ValueError):
        put(os_app, "idea", "bad", problem="вопрос")


def test_context(os_app, tmp_path):
    base = tmp_path / "project "
    put(os_app, "project", "outer", project="А", status="Active", roots=[str(base)])
    put(os_app, "project", "inner", project="Б", status="Paused", roots=[str(base / "inner")])
    put(os_app, "decision", "pause", project="Б", basis="решение", reason="пауза")
    put(os_app, "task", "hide", project="Б", planned="2026-12-13", minutes=10)
    put(
        os_app,
        "finance",
        "private",
        category="доход",
        day="2026-12-01",
        amount=12345,
        currency="RUB",
    )
    c = os_app.query("context", workspace=str(base / "inner" / "src"))
    assert c["card"]["project"] == "Б" and c["decisions"][0]["reason"] == "пауза"
    assert "12345" not in str(c)
    assert not os_app.query("context", workspace=str(tmp_path / "project"))["card"]
    assert not os_app.query("context", workspace=str(base))["decisions"]
    assert not os_app.query("today", on="2026-12-13")["suggested"]
    assert len(Projects(os_app.index).list()) == 2
    p = Projects(os_app.index)
    session = ProjectCheckpoint(project="А", summary="Проверено", source="test")
    p.save(session, apply=True)
    assert os_app.query("context", project="А")["checkpoint"]["project_summary"] == "Проверено"
    assert p.context("А")["path"].endswith(".md")
    assert len(p.list()) == 2


def test_day(os_app):
    put(os_app, "task", "a", planned="2026-12-11", minutes=10)
    put(os_app, "task", "b", planned="2026-12-13", minutes=30, group="b")
    put(os_app, "task", "c", status="done", day="2026-12-12", actual=20, minutes=10, group="b")
    put(os_app, "event", "gym", day="2026-12-13", minutes=60, travel=20)
    r = os_app.query("today", on="2026-12-13", available=140, blocks={"занятия": 20})
    assert r["budget"] == 30 and r["reserved"] == 100 and r["scheduled_minutes"] == 20
    assert r["suggested"][0]["key"] == "b" and r["reconsider"][0]["key"] == "a"
    assert os_app.query("today", on="2026-12-13", energy="низкая", available=200)["budget"] == 20
    assert os_app.query("today", on="2026-12-13", mode="intense", available=500)["budget"] == 240
    assert os_app.query("today", on="2026-12-13", available=60)["budget"] == 0
    week = os_app.query("week", on="2026-12-13")
    assert week["start"] == "2026-12-07" and [x["key"] for x in week["done"]] == [
        x["key"] for x in week["overruns"]
    ] == ["c"]
    assert len(os_app.query("month", on="2026-12-31")["done"]) == 1
    assert not os_app.query("day", on="2026-12-13")["done"]
    assert os_app.query("get", key="a")["record"]["planned"] == "2026-12-11"


def test_moves(os_app):
    a = put(os_app, "task", "a", planned="2026-12-10")
    for d in ["2026-12-11", "2026-12-12"]:
        a = os_app.record("task", "a", {"planned": d}, "test", a["digest"])
    assert len(os_app.query("stuck")["repeated_moves"]) == 1
    assert len(os_app.query("week")["moved"]) == 2


def test_srs(os_app):
    x = put(
        os_app,
        "error",
        "srs",
        subject="Математика",
        topic="угол",
        problem="p",
        wrong="w",
        correct="скрытый ответ",
        cause="Пробел в знаниях",
        review="2026-01-01",
        prompts=["Первый", "Второй"],
    )
    r = os_app.query("practice", on="2026-01-01")
    assert r["items"][0]["question"] == "Первый" and "скрытый ответ" not in str(r)
    for i, (rating, day, review) in enumerate(
        [("сам", 1, 2), ("сам", 2, 5), ("подсказка", 5, 6), ("ответ", 6, 7), ("не решил", 7, 8)]
    ):
        f = {"day": f"2026-01-0{day}", "rating": rating, "attempt_id": str(i)}
        prev = x["digest"]
        x = os_app.record("error", "srs", f, "test", prev)
        assert os_app.record("error", "srs", f, "test", prev)["duplicate"]
        rec = os_app.query("get", key="srs")["record"]
        assert rec["review"] == f"2026-01-0{review}" and rec["repetitions"] == i + 1
        assert not os_app.query("practice", on=f["day"])["items"]
    assert os_app.query("stuck")["repeat_topics"]
    assert os_app.query("month", on="2026-01-31")["repeated"] == {"угол": 3}


def test_rebuild(settings, os_app, tmp_path):
    put(os_app, "task", "abc", text="Квадратные уравнения")
    other = MemoryIndex(settings.model_copy(update={"data_dir": tmp_path / "other"}))
    assert other.search("уравнения").hits
    assert Personal(other).query("get", key="abc")["record"]["text"] == "Квадратные уравнения"
    assert Backups.verify(Backups(settings).create())["files"] >= 1


def test_forma():
    session = {
        "id": "x",
        "startedAt": "2026-12-13T23:00:00Z",
        "finishedAt": "2026-12-13T23:55:00Z",
        "blocks": [
            {
                "exerciseId": "a",
                "sets": [
                    {"done": True, "weight": 20, "reps": 6},
                    {"done": False, "weight": 40, "reps": 3},
                ],
            }
        ],
    }
    data = {
        "workouts": [
            session,
            session,
            {**session, "sample": True, "id": "y"},
            {**session, "finishedAt": None, "id": "z"},
        ]
    }
    assert analyze(data) == analyze({"state": data})
    assert analyze(data)["weeks"] == {"2026-W51": 1}
    r = analyze(data)["exercises"]["a"][0]
    assert r["volume_kg_reps"] == 120 and r["day"] == "2026-12-14"


def test_base_yaml():
    bases = re.findall(r"```base\n(.*?)```", dashboard(), re.S)
    assert len(bases) >= 10
    for b in bases:
        config = yaml.safe_load(b)
        assert config["views"][0]["type"] == "table" and config["filters"]["and"]


def test_mcp_personal(settings, tmp_path):
    config = tmp_path / "test.toml"
    config.write_text(
        f"vault={json.dumps(str(settings.vault))}\ndata_dir={json.dumps(str(settings.data_dir))}\npersonal_os=true\npersonal_writes=true\n"
    )

    async def run(save):
        params = StdioServerParameters(
            command=sys.executable,
            env={"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
            args=[
                "-m",
                "memory_bridge.cli",
                "--config",
                str(config),
                "mcp",
                "--allow-project-writes",
            ]
            + ([] if save else ["--read-only"]),
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
            await client.initialize()
            tools = {t.name for t in (await client.list_tools()).tools}
            assert ("personal_record" in tools) == save
            if save:
                r = await client.call_tool(
                    "personal_record",
                    {
                        "kind": "task",
                        "key": "test",
                        "source": "test",
                        "fields": {"area": "Тест", "title": "Проверка"},
                    },
                )
                assert not r.isError and r.structuredContent["status"] == "saved"
            else:
                r = await client.call_tool(
                    "personal_query", {"action": "get", "params": {"key": "test"}}
                )
                assert not r.isError and r.structuredContent["record"]["title"] == "Проверка"

    anyio.run(run, True)
    anyio.run(run, False)


def test_personal_context_skips_retired_and_warns_on_unreadable_session(os_app):
    put(os_app, "project", "app", project="App", status="Active")
    projects = Projects(os_app.index)
    session = ProjectCheckpoint(project="App", summary="Current", source="test")
    current = projects.save(session, apply=True)
    latest = projects.save(session.model_copy(update={"summary": "Old"}), apply=True)
    path = os_app.vault.root / latest["path"]
    path.write_text(path.read_text().replace("status: active", "status: Archived"))
    context = os_app.query("context", project="App")
    assert context["checkpoint"]["path"] == current["path"]
    assert not context["warnings"]
    path.write_text("---\nupdated: 2026-02-30\n---\n")
    context = os_app.query("context", project="App")
    assert context["checkpoint"]["path"] == current["path"]
    assert context["warnings"] and path.name not in str(context)


def test_personal_context_matches_project_history_across_spelling_and_timezones(os_app):
    put(os_app, "project", "app", project="Мой", status="Active")
    projects = Projects(os_app.index)
    for summary, stamp in [
        ("older", "2026-12-29T15:00:00+03:00"),
        ("newer", "2026-12-29T13:00:00Z"),
    ]:
        item = ProjectCheckpoint(project="Мой", summary=summary, source="test")
        saved = projects.save(item, apply=True)
        path = os_app.vault.root / saved["path"]
        content = re.sub(r"(?m)^updated: .*$", f"updated: '{stamp}'", path.read_text())
        if summary == "newer":
            content = content.replace("project: Мой", "project: Мои\u0306")
        path.write_text(content)
    result = os_app.query("context", project="Мои\u0306")
    assert result["checkpoint"]["project_summary"] == "newer"
    assert result["checkpoint"]["path"] == projects.context("Мой")["path"]


def test_project_card_relay_includes_stale_session_warning(os_app):
    put(os_app, "project", "app", project="App", status="Active")
    saved = Projects(os_app.index).save(
        ProjectCheckpoint(project="App", summary="Prior state", source="test"), apply=True
    )
    path = os_app.vault.root / saved["path"]
    path.write_text(
        "".join(
            "updated: '2000-01-01'\n" if line.startswith("updated:") else line
            for line in path.read_text().splitlines(keepends=True)
        )
    )
    context = os_app.query("context", project="App")
    assert "2000-01-01" in context["warnings"][0]


def test_newer_copy_outside_projects_cannot_replace_the_actual_session(os_app):
    put(os_app, "project", "app", project="App", status="Active")
    projects = Projects(os_app.index)
    session = ProjectCheckpoint(project="App", summary="Approved", source="test")
    current = projects.save(session, apply=True)
    raw = (os_app.vault.root / current["path"]).read_text()
    raw = re.sub(r"(?m)^updated: .*$", "updated: '2099-01-01'", raw)
    raw = re.sub(r"(?m)^id: .*$", "id: imported-copy", raw)
    (os_app.vault.root / "Copy.md").write_text(raw.replace("Approved", "Superseded"))

    assert os_app.query("context", project="App")["checkpoint"]["path"] == current["path"]
    assert projects.context("App")["path"] == current["path"]
    brief = projects.context("App", compact=True)
    assert brief["sources"][0]["citation"] == current["citation"]
    assert brief["sources"][0]["state"] == "Approved"
    assert not brief["warnings"]
    assert projects.context("App", topic="Superseded")["sources"][0]["historical"]
    assert "historical" not in projects.context("App", topic="Approved")["sources"][0]
