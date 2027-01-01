from __future__ import annotations

import subprocess

import anyio
import pytest

from memory_bridge.config import Settings, load_settings
from memory_bridge.git_context import MAX_COMMITS, MAX_FILES, compare, snapshot
from memory_bridge.index import MemoryIndex
from memory_bridge.projects import ProjectCheckpoint, Projects, project_identity
from memory_bridge.proposals import Proposals
from memory_bridge.vault import VaultError

from .test_projects import call, project_server


def git(repo, *args):
    return subprocess.check_output(
        [
            "git",
            "-c",
            "user.name=Demo",
            "-c",
            "user.email=demo@example.invalid",
            "-c",
            "commit.gpgSign=false",
            "-c",
            "core.hooksPath=/dev/null",
            *args,
        ],
        cwd=repo,
        text=True,
    ).strip()


def commit(repo, subject):
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", subject)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "Проект "
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / ".gitignore").write_text(".env\n")
    (root / "app.py").write_text("before")
    commit(root, "Initial")
    return root


@pytest.fixture
def config(repo, settings):
    path = repo.parent / "bridge.toml"
    path.write_text('vault = "vault"\ndata_dir = "data"\n[git_repositories]\n"Demo" = "Проект "\n')
    return path


@pytest.fixture
def projects(config):
    return Projects(MemoryIndex(load_settings(config)))


def checkpoint(**changes):
    return ProjectCheckpoint(project="Demo", summary="Catalog", source="test", **changes)


def test_git_save_resume_and_deduplication(projects, repo):
    item = checkpoint(next_steps=["Add CSV export"], decisions=["Keep app.py small"])
    original = projects.save(item, apply=True)
    assert original["git"]["head"] == git(repo, "rev-parse", "HEAD")
    assert original["git"]["branch"] == "main"
    assert projects.save(item, apply=True)["duplicate"]
    assert projects.context("demo")["git"]["relation"] == "same"
    note = projects.index.vault.root / original["path"]
    raw = note.read_text()
    assert original["git"]["head"] in raw and str(repo) not in raw
    (repo / "app.py").write_text("new private code")
    sha = commit(repo, "feat: implement CSV export")
    context = projects.context(original["project_id"])
    info = context["git"]
    assert info["relation"] == "ahead" and info["ahead"] == 1 and info["behind"] == 0
    assert info["changed_files"] == ["app.py"]
    assert info["commits"] == [{"sha": sha, "subject": "feat: implement CSV export"}]
    assert "new private code" not in str(context)
    decision, step = info["review"]
    assert decision["section"] == "decisions" and decision["files"] == ["app.py"]
    assert step["section"] == "next_steps" and step["commits"] == [sha]
    assert raw.splitlines()[int(step["citation"].split(":L")[-1]) - 1] == "- Add CSV export"
    assert note.read_text() == raw
    new = projects.save(item, apply=True)
    assert not new["duplicate"] and original["path"] != new["path"]
    assert projects.context("Demo")["git"]["relation"] == "same"


def test_dirty_tree_counts_and_russian_review(repo, config):
    projects = Projects(MemoryIndex(load_settings(config).model_copy(update={"language": "ru"})))
    (repo / "app.py").write_text("staged")
    git(repo, "add", "app.py")
    (repo / "app.py").write_text("unstaged")
    (repo / "код с пробелами.py").write_text("private text")
    (repo / ".env").write_text("ignored")
    index = repo / ".git" / "index"
    before = index.read_bytes(), index.stat().st_mtime_ns
    result = projects.save(checkpoint(next_steps=["Проверить app.py"]), apply=True)
    assert result["git"] == dict(
        head=git(repo, "rev-parse", "HEAD"),
        branch="main",
        staged=1,
        unstaged=1,
        untracked=1,
        conflicts=0,
    )
    info = projects.context("Demo")["git"]
    assert info["working_tree"] == [
        {"path": "app.py", "status": "MM"},
        {"path": "код с пробелами.py", "status": "??"},
    ]
    assert info["review"][0]["files"] == ["app.py"]
    assert "код с пробелами.py" not in (projects.index.vault.root / result["path"]).read_text()
    assert (index.read_bytes(), index.stat().st_mtime_ns) == before


def test_pending_preserves_snapshot_at_request_time(projects, repo):
    pending = projects.save(checkpoint())
    assert pending["status"] == "pending" and not projects.index.vault.paths()
    (repo / "app.py").write_text("change")
    commit(repo, "Later change")
    Proposals(projects.index).approve(pending["proposal_id"])
    info = projects.context("Demo")["git"]
    assert info["saved"] == pending["git"] and info["ahead"] == 1


def test_unbound_projects_and_registrations_do_not_probe_git(repo, projects, monkeypatch):
    def unexpected(*args):
        pytest.fail("unexpected Git call")

    monkeypatch.setattr("memory_bridge.git_context._git", unexpected)
    item = ProjectCheckpoint(
        project="Demo 2", summary="Other", source="test", artifacts=[str(repo)]
    )
    saved = projects.save(item, apply=True)
    assert "git" not in saved and "git" not in projects.context("Demo 2")
    registration = projects.save(checkpoint(kind="registration"), apply=True)
    assert "git" not in registration


def test_legacy_and_invalid_baselines(projects, settings, repo):
    legacy = Projects(MemoryIndex(settings)).save(checkpoint(), apply=True)
    assert projects.context("Demo")["git"]["relation"] == "no_baseline"
    assert "git" not in projects.index.get(legacy["note_id"])["metadata"]
    saved = projects.save(checkpoint(), apply=True)
    path = settings.vault / saved["path"]
    raw = path.read_text()
    path.write_text(raw.replace(saved["git"]["head"], "--help"))
    ctx = projects.context("Demo")
    assert ctx["git"]["relation"] == "invalid_baseline" and ctx["warnings"]
    with pytest.raises(VaultError, match="occupied"):
        projects.save(checkpoint(), apply=True)
    path.write_text(raw.replace(saved["git"]["head"], "a" * 40))
    assert projects.context("Demo")["git"]["relation"] == "history_unavailable"


def test_unavailable_git_does_not_break_handoffs(projects, repo, monkeypatch):
    subfolder = repo / "subfolder"
    subfolder.mkdir()
    assert snapshot(subfolder) is None
    monkeypatch.setenv("PATH", "")
    saved = projects.save(checkpoint(), apply=True)
    assert saved["status"] == "saved" and saved["warnings"]
    result = projects.context("Demo")
    assert result["git"]["relation"] == "unavailable"
    assert result["warnings"] and "Catalog" in result["markdown"]


def test_unborn_detached_and_diverged_history(repo, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    git(empty, "init", "-q", "-b", "main")
    initial = snapshot(empty)
    assert initial["head"] is None and initial["branch"] == "main"
    assert compare(empty, initial)["relation"] == "unborn"
    base = snapshot(repo)
    (repo / "app.py").write_text("main")
    commit(repo, "Main")
    main = snapshot(repo)
    git(repo, "checkout", "-q", "--detach", base["head"])
    info = compare(repo, main)
    assert info["relation"] == "behind" and info["behind"] == 1
    assert info["current"]["branch"] is None and info["branch_changed"]
    git(repo, "checkout", "-qb", "feature")
    (repo / "app.py").write_text("other")
    commit(repo, "Other")
    info = compare(repo, main)
    assert info["relation"] == "diverged" and info["ahead"] == info["behind"] == 1
    assert [c["subject"] for c in info["commits"]] == ["Other"]


def test_bounded_output_and_sensitive_labels(repo):
    base = snapshot(repo)
    for n in range(MAX_COMMITS):
        (repo / f"part{n}").touch()
        commit(repo, f"Part {n}")
    for n in range(MAX_FILES + 1):
        (repo / f"more{n}").touch()
    commit(repo, "token=synthetic-example")
    for n in range(MAX_FILES + 1):
        (repo / f"local{n}").touch()
    info = compare(repo, base)
    assert len(info["working_tree"]) == MAX_FILES and info["working_tree_truncated"]
    assert info["current"]["untracked"] == MAX_FILES + 1
    assert len(info["commits"]) == MAX_COMMITS and info["ahead"] == MAX_COMMITS + 1
    assert len(info["changed_files"]) == MAX_FILES and info["changed_files_count"] > MAX_FILES
    assert "synthetic-example" not in str(info)


def test_config_rejects_ambiguous_names(settings, repo):
    with pytest.raises(ValueError, match="distinct"):
        Settings(vault=settings.vault, git_repositories={"Demo": repo, "demo": repo})


def test_mcp_git_handoff_across_processes(config, repo):
    async def scenario():
        async with project_server(config, "--allow-project-writes") as client:
            saved = await call(client, "memory_save_project", checkpoint=checkpoint().model_dump())
            assert saved["git"]["branch"] == "main"
        (repo / "app.py").write_text("next")
        commit(repo, "Change")
        async with project_server(config, "--read-only") as client:
            ctx = await call(client, "memory_project_context", project=project_identity("Demo"))
            assert ctx["git"]["saved"] == saved["git"] and ctx["git"]["ahead"] == 1

    anyio.run(scenario)


def test_conflicts_are_separate_from_regular_edits(repo):
    git(repo, "checkout", "-qb", "feature")
    (repo / "app.py").write_text("feature")
    commit(repo, "Change in feature")
    git(repo, "checkout", "-q", "main")
    (repo / "app.py").write_text("main")
    commit(repo, "Change in main")
    base = snapshot(repo)
    with pytest.raises(subprocess.CalledProcessError):
        git(repo, "merge", "--no-edit", "feature")
    result = compare(repo, base)
    assert result["current"]["conflicts"] == 1
    assert result["current"]["staged"] == result["current"]["unstaged"] == 0
    assert result["working_tree"] == [{"path": "app.py", "status": "UU"}]


def test_note_cannot_redirect_project_id_to_another_repository(projects, monkeypatch):
    item = ProjectCheckpoint(project="Other", summary="Separate", source="test")
    saved = projects.save(item, apply=True)
    file = projects.index.vault.root / saved["path"]
    file.write_text(file.read_text().replace("project: Other", "project: Demo"))
    monkeypatch.setattr("memory_bridge.git_context._git", lambda *_: pytest.fail("Git called"))
    assert "git" not in projects.context(saved["project_id"])
    assert "git" not in projects.context(saved["project_id"], compact=True)


def test_git_env_cannot_redirect_comparison(repo, tmp_path, monkeypatch):
    original = snapshot(repo)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "not-the-project"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    assert snapshot(repo) == original


def test_unrelated_repository_does_not_show_commit_history(repo, tmp_path):
    other = tmp_path / "other"
    git(tmp_path, "init", "-q", "-b", "main", str(other))
    (other / "other.py").touch()
    commit(other, "Unrelated")
    info = compare(other, snapshot(repo))
    assert info["relation"] == "history_unavailable"
    assert "commits" not in info and "changed_files" not in info


def test_saved_clean_session_reports_only_relevant_working_files(projects, repo):
    projects.save(checkpoint(next_steps=["Update app.py", "Review old_app.py"]), apply=True)
    (repo / "app.py").write_text("change")
    info = projects.context("Demo")["git"]
    assert info["relation"] == "same" and info["current"]["unstaged"] == 1
    assert len(info["review"]) == 1 and info["review"][0]["files"] == ["app.py"]


def test_compact_git_review_is_bounded_and_focus_never_probes_git(projects, repo, monkeypatch):
    saved = projects.save(
        checkpoint(next_steps=["Add CSV export"], decisions=["Keep app.py small"]), apply=True
    )
    (repo / "app.py").write_text("private code")
    sha = commit(repo, "feat: implement CSV export")
    (repo / "extra.py").write_text("untracked")
    result = projects.context("Demo", compact=True)
    info = result["git"]
    assert info["relation"] == "ahead" and info["ahead"] == 1
    assert info["current_dirty"] and not info["saved_dirty"]
    decision, step = info["review"]
    assert decision["files"] == ["app.py"] and step["commits"] == [sha[:12]]
    note = projects.index.vault.root / saved["path"]
    assert note.read_text().splitlines()[step["line"] - 1] == "- Add CSV export"
    for hidden in ("private code", "extra.py", "feat: implement", sha, str(repo)):
        assert hidden not in str(result)
    small = projects.context("Demo", compact=True, token_budget=512)
    assert small["truncated"] and small["sources"][0]["next"] == "- Add CSV export"
    monkeypatch.setattr("memory_bridge.git_context._git", lambda *_: pytest.fail("Git called"))
    focused = projects.context("Demo", topic="CSV")
    assert "git" not in focused and "CSV" in focused["sources"][0]["text"]


def test_git_hints_ignore_fenced_decision_examples_and_keep_line_numbers(projects, repo):
    item = ProjectCheckpoint(
        project="Demo",
        summary="Sample\n```markdown\n## Decisions\n- Keep app.py\n```",
        next_steps=["Review app.py"],
        source="test",
    )
    saved = projects.save(item, apply=True)
    (repo / "app.py").write_text("updated")
    (full,) = projects.context("Demo")["git"]["review"]
    (compact,) = projects.context("Demo", compact=True)["git"]["review"]
    lines = (projects.index.vault.root / saved["path"]).read_text().splitlines()
    assert full["section"] == "next_steps"
    assert full["citation"].endswith(f":L{compact['line']}")
    assert lines[compact["line"] - 1] == "- Review app.py"


def test_git_hints_do_not_treat_legacy_ideas_as_decisions(projects, repo):
    item = checkpoint(unconfirmed=["Draft\n## Decisions\n- Consider app.py"])
    saved = projects.save(item, apply=True)
    path = projects.index.vault.root / saved["path"]
    path.write_text(path.read_text().replace(" ## Decisions", "## Decisions"))
    (repo / "app.py").write_text("changed")
    assert not projects.context("Demo")["git"]["review"]
    assert "review" not in projects.context("Demo", compact=True)["git"]
