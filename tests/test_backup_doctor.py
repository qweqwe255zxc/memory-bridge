from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from memory_bridge.backup import Backups
from memory_bridge.context_export import write_ai_context
from memory_bridge.diagnostics import doctor
from memory_bridge.index import MemoryIndex
from memory_bridge.initialize import initialize_vault
from memory_bridge.proposals import Proposals
from memory_bridge.vault import VaultError

from .conftest import write_note, write_project_note


def test_backup_restore_includes_private_attachments_and_state(index: MemoryIndex, tmp_path: Path):
    write_note(index.settings.vault)
    private = write_note(index.settings.vault, "Private/secret.md", extra="private: true\n")
    attachment = index.settings.vault / "photo.bin"
    attachment.write_bytes(bytes(range(256)))
    state = Proposals(index)
    identity = state.propose("Pending", "user")["id"]
    backup = Backups(index.settings).create()
    output = Backups.restore(backup, tmp_path / "restored")
    root = Path(output["vault"])
    assert (root / "Learning.md").read_bytes() == (
        index.settings.vault / "Learning.md"
    ).read_bytes()
    assert (root / "Private/secret.md").read_bytes() == private.read_bytes()
    assert (root / "photo.bin").read_bytes() == attachment.read_bytes()
    assert Path(output["state"]).is_file()
    assert identity.encode() in Path(output["state"]).read_bytes()
    with pytest.raises(VaultError, match="must not exist"):
        Backups.restore(backup, tmp_path / "restored")


@pytest.mark.parametrize(
    "name",
    [
        "vault/../../escape",
        "/tmp/escape",
        "vault/a\\b",
        "vault//a.md",
        "vault/./a.md",
    ],
)
def test_restore_rejects_traversal(tmp_path: Path, name: str):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr(name, b"bad")
        output.writestr(
            "manifest.json",
            json.dumps(
                {
                    "version": 1,
                    "files": {name: hashlib.sha256(b"bad").hexdigest()},
                }
            ),
        )
    with pytest.raises(VaultError, match="path"):
        Backups.verify(archive)
    with pytest.raises(VaultError, match="path"):
        Backups.restore(archive, tmp_path / "result")
    assert not (tmp_path / "result").exists()


def test_restore_rejects_corrupt_content(tmp_path: Path):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("vault/one.md", b"wrong")
        output.writestr(
            "manifest.json",
            json.dumps(
                {
                    "version": 1,
                    "files": {"vault/one.md": hashlib.sha256(b"original").hexdigest()},
                }
            ),
        )
    with pytest.raises(VaultError, match="checksum"):
        Backups.restore(archive, tmp_path / "result")
    assert not (tmp_path / "result").exists()


def test_doctor_detects_corrupt_latest_backup(index: MemoryIndex):
    backup = Backups(index.settings).create()
    assert Backups.verify(backup)["files"] == 0
    backup.write_bytes(b"not a zip")
    report = doctor(index)
    assert not report["ok"]
    assert any("backup" in error.lower() for error in report["errors"])


def test_init_idempotent_preserves_user_content(tmp_path: Path):
    root = tmp_path / "vault"
    initialize_vault(root, git=True)
    (root / "01_Profile/About.md").write_text("User content")
    assert initialize_vault(root)["created"] == []
    assert (root / "01_Profile/About.md").read_text() == "User content"
    assert (root / ".git").is_dir()
    assert (root / "03_Learning/Machine_Learning").is_dir()


def test_doctor_duplicate_frontmatter_links_and_index_drift(index: MemoryIndex):
    write_note(index.settings.vault, "One.md", "[[Missing]]")
    write_note(index.settings.vault, "Two.md", "Other")
    (index.settings.vault / "Bad.md").write_text("---\ninvalid: [\n---\n")
    report = doctor(index)
    assert not report["ok"]
    assert any("Duplicate id" in e for e in report["errors"])
    assert any("YAML" in e for e in report["errors"])
    assert any("wikilink" in e for e in report["warnings"])
    assert any("differs" in e for e in report["warnings"])


@pytest.mark.parametrize("extension", ["pdf", "docx", "xlsx", "png", "txt", "zip", "json"])
def test_doctor_resolves_attachments_without_indexing(index: MemoryIndex, extension: str):
    root = index.settings.vault
    folder = root / "Проект" / "Файлы"
    folder.mkdir(parents=True)
    name = f"Задание 1.{extension}"
    attachment = folder / name
    attachment.write_bytes(b"\xff\xfe\x00")
    write_note(
        root,
        "Проект/Описание.md",
        f"[[Проект/Файлы/{name}|Оригинал]] ![[Файлы/{name}#page=2|300]] [[{name}]]",
    )
    assert index.sync().indexed == 1
    report = doctor(index)
    assert report["ok"] and report["notes"] == 1
    assert not any("wikilink" in w for w in report["warnings"])
    assert index.vault.paths() == ["Проект/Описание.md"]
    assert not index.vault.permitted(attachment.relative_to(root).as_posix())


def test_doctor_checks_relative_attachment_paths_and_detects_removal(index: MemoryIndex):
    root = index.settings.vault
    (root / "Files").mkdir()
    attachment = root / "Files" / "diagram.png"
    attachment.touch()
    write_note(root, "Notes/Test.md", "![[../Files/diagram.png]] [[Wrong/diagram.png]]")
    before = [w for w in doctor(index)["warnings"] if "wikilink" in w]
    assert len(before) == 1 and "[[Wrong/diagram.png]]" in before[0]
    attachment.unlink()
    after = [w for w in doctor(index)["warnings"] if "wikilink" in w]
    assert len(after) == 2 and any("[[../Files/diagram.png]]" in w for w in after)


def test_doctor_ignores_hidden_excluded_and_symlinked_attachments(index: MemoryIndex):
    root = index.settings.vault
    for folder in ("Private", ".hidden"):
        (root / folder).mkdir()
        (root / folder / "data.pdf").touch()
    outside = root.parent / "outside.pdf"
    outside.touch()
    (root / "shortcut.pdf").symlink_to(outside)
    (root / "folder.pdf").mkdir()
    targets = [
        "Private/data.pdf",
        ".hidden/data.pdf",
        "shortcut.pdf",
        "folder.pdf",
        "data.pdf",
        "../outside.pdf",
    ]
    write_note(root, text=" ".join(f"[[{name}]]" for name in targets))
    warnings = doctor(index)["warnings"]
    for name in targets:
        assert any(f"[[{name}]]" in w for w in warnings)


def test_ai_context_export_is_excluded_and_backed_up(index: MemoryIndex):
    initialize_vault(index.settings.vault)
    write_note(index.settings.vault)
    result = index.context("SQLite")
    output = write_ai_context(index, result.markdown)
    assert Path(output["backup"]).exists()
    assert Path(output["path"]).read_text().startswith("---\nmemory_bridge: exclude")
    write_ai_context(index, result.markdown)
    assert not any(h.path == "99_System/AI_Context.md" for h in index.search("SQLite").hits)


@pytest.mark.parametrize(
    "content",
    [
        "User authored context",
        "User wrote a guide\n```yaml\nmemory_bridge: exclude\n```",
    ],
)
def test_ai_context_refuses_user_authored_file(index: MemoryIndex, content: str):
    target = index.settings.vault / "99_System/AI_Context.md"
    target.parent.mkdir()
    target.write_text(content)
    with pytest.raises(ValueError, match="user-authored"):
        write_ai_context(index, "Generated")
    assert target.read_text() == content


def test_init_does_not_follow_dangling_gitignore(tmp_path: Path):
    root = tmp_path / "vault"
    root.mkdir()
    outside = tmp_path / "outside"
    (root / ".gitignore").symlink_to(outside)
    initialize_vault(root)
    assert not outside.exists()


def test_backup_roundtrips_literal_backslashes_and_percent_names(index, tmp_path):
    root = index.settings.vault
    names = [r"notes\2026.md", "notes%5C2026.md", r"one\two/100%5C\done.md", "notes/2026.md"]
    for name in names:
        (root / name).parent.mkdir(exist_ok=True)
        (root / name).write_text(name)
    backup = Backups(index.settings).create()
    assert Backups.verify(backup)["files"] == len(names)
    restored = Path(Backups.restore(backup, tmp_path / "out")["vault"])
    for name in names:
        assert (restored / name).read_text() == name


@pytest.mark.parametrize("with_state", [False, True])
def test_restore_empty_vault_creates_returned_directory(index, tmp_path, with_state):
    if with_state:
        Proposals(index)
    result = Backups.restore(Backups(index.settings).create(), tmp_path / "out")
    assert Path(result["vault"]).is_dir()
    assert not list(Path(result["vault"]).iterdir())
    assert bool(result.get("state")) == with_state


def test_doctor_checks_relative_notes_against_real_paths(index):
    root = index.settings.vault
    other = write_note(root, "Doc.md", identity="doc")
    write_note(root, "Other/Doc.md", identity="other")
    write_note(
        root,
        "Folder/Note.md",
        "[[../Doc]] [[../Doc.md#Heading|text]] [[../../Doc.md]] [[../Missing]]",
    )
    warnings = [w for w in doctor(index)["warnings"] if "wikilink" in w]
    assert len(warnings) == 2
    assert any("../../Doc.md" in w for w in warnings)
    assert any("../Missing" in w for w in warnings)
    other.unlink()
    assert len([w for w in doctor(index)["warnings"] if "wikilink" in w]) == 4


def test_doctor_rejects_unrestorable_legacy_backup(index):
    backups = Backups(index.settings)
    archive = backups.create()
    name = r"vault/notes\2026.md"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr(name, b"example")
        output.writestr(
            "manifest.json",
            json.dumps({"version": 1, "files": {name: hashlib.sha256(b"example").hexdigest()}}),
        )
    report = doctor(index)
    assert not report["ok"]
    assert any("backup member path" in e for e in report["errors"])


def test_doctor_isolation_counts_backlinks_and_skips_self_links_and_code(index):
    root = index.settings.vault
    write_note(root, "A.md", "Go [[B#Section|more]]", identity="a")
    write_note(root, "B.md", "Inbound only", identity="b")
    write_note(root, "C.md", "[[C]]\n`[[D]]`\n```\n[[Missing]]\n```", identity="c")
    write_note(root, "D.md", "Alone", identity="d")
    write_project_note(index, "Archived.md", "[[D]]", status="archived")
    write_note(root, "Private/Secret.md", "[[D]]", identity="secret")
    write_note(root, "Hidden.md", "[[D]]", "private: true\n", identity="hidden")
    index.sync()
    before = {p: p.read_bytes() for p in root.rglob("*.md")}
    report = doctor(index)
    assert report["ok"] and report["graph"]["isolated"] == ["C.md", "D.md"]
    assert any("isolated" in w for w in report["warnings"])
    assert "Missing" not in str(report) and "Hidden.md" not in str(report)
    assert before == {p: p.read_bytes() for p in root.rglob("*.md")}


def test_doctor_disambiguates_paths_and_aliases_on_disk_without_refresh(index):
    root = index.settings.vault
    write_note(root, "A/Plan.md", "A", "aliases: [Выбор]\n", "a")
    write_note(root, "Home.md", "[[Plan]] [[выбор#A|Подробнее]] [[A/Plan]]", identity="home")
    index.sync()
    assert not doctor(index)["graph"]["ambiguous"]
    new = write_note(root, "B/Plan.md", "B", "aliases: [ВЫБОР]\n", "b")
    write_note(root, "B/Start.md", "[[./Plan.md]]", identity="start")
    write_project_note(index, "C/Plan.md", "Private", sensitivity="secret")
    report = doctor(index)
    assert report["ok"] and not report["graph"]["isolated"]
    assert report["graph"]["ambiguous"] == [
        {"source": "Home.md", "link": link, "candidates": ["A/Plan.md", "B/Plan.md"]}
        for link in ("Plan", "выбор#A")
    ]
    assert "C/Plan.md" not in str(report)
    assert any("Index differs" in w for w in report["warnings"])
    with index.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 2
    new.unlink()
    assert not doctor(index)["graph"]["ambiguous"]


def test_doctor_duplicates_ignore_frontmatter_archived_and_empty_notes(index):
    write_project_note(index, "One.md", "Текст\nДве строки", id="one")
    two = write_project_note(index, "Two.md", "Текст\nДве строки", id="two")
    two.write_bytes(two.read_bytes().replace(b"\n", b"\r\n"))
    write_project_note(index, "Three.md", "Текст\nДве строки", status="outdated")
    write_project_note(index, "Four.md", "Текст\nДве строки", memory_bridge="exclude")
    for title in ("Empty", "Blank"):
        write_project_note(index, f"{title}.md", "  ")
    report = doctor(index)
    assert report["ok"] and report["graph"]["duplicates"] == [["One.md", "Two.md"]]
    assert any("duplicate note bodies" in w for w in report["warnings"])
    two.write_text("New data")
    assert not doctor(index)["graph"]["duplicates"]


def test_doctor_isolation_includes_project_edges_and_scopes_shared_terms(index):
    write_project_note(index, "Home.md", "Project", type="project")
    write_project_note(index, "Task.md", "Check CSV", personal="task")
    write_project_note(index, "Files.md", "See src/lib.py")
    write_project_note(index, "Rule.md", "Configuration", files=["src/lib.py"])
    write_project_note(index, "Other.md", "See src/lib.py elsewhere", project="Other")
    write_project_note(index, "Chapter.md", "Lesson", topic="Синус")
    write_project_note(index, "Issue.md", "Mistake", topic="синус")
    graph = doctor(index)["graph"]
    assert graph["isolated"] == ["Other.md"]


def test_doctor_cli_reports_graph_findings_as_warnings(index, tmp_path):
    import subprocess
    import sys

    write_note(index.settings.vault, "Single.md", "Stand-alone")
    config = tmp_path / "demo.toml"
    config.write_text('vault="vault"\ndata_dir="data"\n')
    raw = subprocess.check_output(
        [sys.executable, "-m", "memory_bridge.cli", "--config", str(config), "doctor"]
    )
    report = json.loads(raw)
    assert report["ok"] and report["graph"]["isolated"] == ["Single.md"]
