"""Language choices must preserve existing notes and their revision history."""

import re

import pytest

from memory_bridge.cli import parser, run
from memory_bridge.config import load_settings
from memory_bridge.index import MemoryIndex
from memory_bridge.personal.service import Personal
from memory_bridge.personal.views import dashboard
from memory_bridge.projects import ProjectCheckpoint, Projects
from memory_bridge.vault import VaultError


def localized(settings, language):
    return MemoryIndex(settings.model_copy(update={"language": language}))


@pytest.mark.parametrize("language", ["en", "ru"])
def test_init_sets_template_language(tmp_path, language, monkeypatch):
    monkeypatch.delenv("MEMORY_BRIDGE_VAULT", raising=False)
    config = tmp_path / "bridge.toml"
    vault = tmp_path / "vault"
    args = ["--config", str(config), "init", str(vault)]
    if language == "ru":
        args += ["--language", "ru"]
    assert run(parser().parse_args(args)) == 0
    assert load_settings(config).language == language
    note = vault / "01_Profile/About.md"
    original = note.read_bytes()
    assert ("Include only" if language == "en" else "Заполните") in original.decode()
    assert run(parser().parse_args(args[:4])) == 0
    assert note.read_bytes() == original
    assert load_settings(config).language == language


@pytest.mark.parametrize("first,second", [("ru", "en"), ("en", "ru")])
def test_checkpoint_survives_language_switch(settings, first, second):
    checkpoint = ProjectCheckpoint(
        project="Demo",
        summary="Demo",
        source="test",
        goal="Index books",
        decisions=["SQLite"],
        next_steps=["Export CSV"],
        completed=["Import"],
        blockers=["Missing files"],
        artifacts=["/test "],
        unconfirmed=["PDF"],
    )
    saved = Projects(localized(settings, first)).save(checkpoint, apply=True)
    file = settings.vault / saved["path"]
    original = file.read_bytes()
    assert ("## Decisions" if first == "en" else "## Принятые решения") in original.decode()
    other = Projects(localized(settings, second))
    again = other.save(checkpoint, apply=True)
    assert again["duplicate"] and again["citation"] == saved["citation"]
    assert file.read_bytes() == original
    assert other.context("Demo")["path"] == saved["path"]
    file.write_bytes(original + b"\nManual edit\n")
    with pytest.raises(VaultError, match="occupied"):
        other.save(checkpoint, apply=True)


def test_legacy_task_paths_and_revisions(settings):
    ru = Personal(localized(settings, "ru"))
    en = Personal(localized(settings, "en"))
    one = ru.record("task", "read", {"title": "Read", "area": "Books"}, "test")
    assert "/Задачи/" in one["path"]
    path = settings.vault / one["path"]
    assert "## Мои заметки" in path.read_text()
    two = ru.record("task", "read", {"minutes": 5}, "test", one["digest"])
    three = en.record("task", "read", {"minutes": 10}, "test", two["digest"])
    assert three["path"] == one["path"]
    versions = en.query("history", key="read")["versions"]
    assert len(versions) == 2 and set(ru.query("history", key="read")["versions"]) == set(versions)
    assert any("/Versions/" in item for item in versions)
    assert any("/Версии/" in item for item in versions)
    assert "**Planned minutes**" in path.read_text()
    assert "## Мои заметки" in path.read_text()  # preserved manual section


def test_english_personal_defaults_and_validation(index):
    app = Personal(index)
    task = app.record("task", "read", {"title": "Read", "area": "Books"}, "test")
    assert "/Tasks/" in task["path"]
    note = index.vault.read(task["path"])
    assert note.metadata["basis"] == "reported"
    assert not re.search("[а-яА-ЯёЁ]", note.text + dashboard())
    assert "## Главное" in dashboard("ru")
    app.record(
        "decision",
        "choice",
        dict(title="DB", area="Books", basis="decision", reason="Offline access"),
        "test",
    )
    with pytest.raises(ValueError, match="amount and currency"):
        app.record(
            "finance",
            "ticket",
            dict(title="Bus", area="Travel", day="2026-01-01", category="expense"),
            "test",
        )
    with pytest.raises(ValueError, match="hypothesis"):
        app.record("task", "read", {"basis": "гипотеза"}, "test", task["digest"])


def test_multilingual_practice_ratings(settings):
    en = Personal(localized(settings, "en"))
    ru = Personal(localized(settings, "ru"))
    entry = en.record(
        "error",
        "sort",
        dict(
            title="Sort",
            area="Library",
            subject="Books",
            topic="Titles",
            problem="Sort titles",
            wrong="No order",
            cause="knowledge gap",
            correct="Alphabetical",
            review="2026-01-01",
        ),
        "test",
    )
    assert "/Errors/" in entry["path"]
    for i, (app, day, rating) in enumerate(
        [(en, 1, "independent"), (ru, 1, "сам"), (ru, 2, "сам"), (en, 2, "independent")]
    ):
        entry = app.record(
            "error",
            "sort",
            dict(day=f"2026-01-0{day}", rating=rating, attempt_id=str(i)),
            "test",
            entry["digest"],
        )
    assert en.query("get", key="sort")["record"]["stage"] == 2
    assert not en.query("month", on="2026-01-31")["repeated"]
    assert not ru.query("stuck")["repeat_topics"]
