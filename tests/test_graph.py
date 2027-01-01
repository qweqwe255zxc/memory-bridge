from __future__ import annotations

import json
import re
import subprocess
import sys

import anyio
import pytest

from memory_bridge.diagnostics import doctor
from memory_bridge.embeddings import EmbeddingError
from memory_bridge.index import MemoryIndex
from memory_bridge.projects import ProjectCheckpoint, Projects, project_identity
from memory_bridge.proposals import Changes, Proposals
from memory_bridge.vault import VaultError

from .conftest import write_project_note as write
from .test_index import FakeEmbedder
from .test_projects import project_server


def save(index, summary, **kwargs):
    return Projects(index).save(
        ProjectCheckpoint(project="Demo", summary=summary, source="local:test", **kwargs),
        apply=True,
    )


def brief(index, **kwargs):
    return Projects(index).context("Demo", compact=True, **kwargs)


def paths(result):
    return [s["citation"].rsplit(":L", 1)[0] for s in result["sources"]]


def rendered(data):
    return json.dumps(data, ensure_ascii=False, indent=2).encode() + b"\n"


def test_graph_alias_relative_backlink_and_two_hop_limit(index):
    write(index, "Notes/Start.md", "Export [[Policy#Why|details]]", type="project")
    write(index, "ADR/Pick.md", "One row only. [[../Notes/Start.md]]", aliases=["Policy"])
    write(index, "Check.md", "Check quoting [[ADR/Pick]]")
    write(index, "Far.md", "Three steps [[Check]]")
    result = brief(index)
    assert paths(result) == ["Notes/Start.md", "ADR/Pick.md", "Check.md"]
    assert result["sources"][1]["via"] == "link"
    assert result["sources"][2]["via"] == "backlink"
    assert [s["from"] for s in result["sources"][1:]] == [1, 2]
    assert brief(index) == result
    assert Projects(index).context(project_identity("Demo"), compact=True) == result


def test_graph_late_targets_renames_and_ambiguous_names(index):
    write(index, "Project.md", "Go to [[Policy]]", type="project")
    assert paths(brief(index)) == ["Project.md"]
    doc = write(index, "A/Policy.md", "Use WAL")
    assert paths(brief(index)) == ["Project.md", "A/Policy.md"]
    other = write(index, "B/Policy.md", "Other")
    assert paths(brief(index)) == ["Project.md"]
    other.unlink()
    doc.rename(doc.with_name("New.md"))
    assert paths(brief(index)) == ["Project.md"]
    write(index, "A/New.md", "Decision", aliases=["POLICY"])
    assert paths(brief(index)) == ["Project.md", "A/New.md"]
    write(index, "Project.md", "No more links", type="project")
    assert paths(brief(index)) == ["Project.md"]
    with index.connect() as db:
        assert not db.execute("SELECT 1 FROM graph_terms WHERE kind='link'").fetchall()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_graph_respects_exclusions_and_rechecks_after_edits(index):
    write(index, "Root.md", "[[B]] [[C]] [[D]] [[E]] [[F]] [[G]] [[H]]", type="project")
    write(index, "B.md", "Hidden", private=True)
    write(index, "C.md", "Hidden", sensitivity="secret")
    write(index, "D.md", "Hidden", memory_bridge="exclude")
    write(index, "Private/E.md", "Hidden")
    write(index, "F.md", "Hidden", status="outdated")
    write(index, "G.md", "Hidden", status="archived")
    write(index, "H.md", "Visible [[Hidden]]")
    write(index, "Hidden.md", "Hidden contents", private=True)
    assert paths(brief(index)) == ["Root.md", "H.md"]
    write(index, "H.md", "Changed", private=True)
    assert paths(brief(index, cross_project=True)) == ["Root.md"]
    assert not brief(index, topic="Changed")["sources"]
    with index.connect() as db:
        assert not db.execute("SELECT 1 FROM graph_terms WHERE path='H.md'").fetchone()


def test_graph_skips_out_of_scope_unless_requested_and_stops_at_boundary(index):
    write(index, "Home.md", "Local [[Other]]", type="project", topic="Headers")
    write(index, "Other.md", "External decision [[More]]", project="Demo Beta")
    write(index, "More.md", "Do not follow", project="Demo Beta")
    write(index, "Unrelated.md", "Local unrelated", project="Third")
    write(index, "Sibling.md", "Shared topic", project="Third", topic="HEADERS")
    write(index, "Untitled.md", "[[Home]]", project=None)
    assert paths(brief(index)) == ["Home.md"]
    assert not brief(index, topic="External")["sources"]
    result = brief(index, cross_project=True)
    assert paths(result) == ["Home.md", "Other.md", "Sibling.md"]
    assert [(s["via"], s["project"]) for s in result["sources"][1:]] == [
        ("link", "Demo Beta"),
        ("topic", "Third"),
    ]
    assert "Do not follow" not in str(result)


def test_graph_only_uses_the_current_handoff_for_resume(index):
    old = save(index, "Obsolete historicalsignal")
    new = save(index, "Use CSV", decisions=["Choose SQLite"], next_steps=["Test quotes"])
    save(index, "Registered later", kind="registration")
    result = brief(index)
    assert len(result["sources"]) == 1
    source = result["sources"][0]
    assert source["citation"] == new["citation"]
    assert source["state"] == "Use CSV"
    assert "Test quotes" in source["next"] and "SQLite" in source["decisions"]
    assert "history" not in result and "markdown" not in result
    assert "Obsolete" not in str(result)
    history = brief(index, topic="historicalsignal")["sources"][0]
    assert history["historical"] and history["citation"].startswith(old["path"])
    assert "Obsolete" in history["text"]


def test_graph_matches_clues_across_notes_not_just_keyword_hits(index):
    write(index, "Task.md", "Verify watermark in src/format.py", personal="task")
    write(index, "Rule.md", "Use half-even rounding.", files=["src/format.py"], commit="c" * 40)
    write(index, "Test.md", "Total stays exact.", git={"head": "c" * 40})
    write(index, "Noise.md", "Other unrelated file.", files=["other/format.py"])
    result = brief(index, topic="watermark")
    assert paths(result) == ["Task.md", "Rule.md", "Test.md"]
    assert result["sources"][1]["via"] == "file"
    assert result["sources"][2]["via"] == "commit"
    assert "half-even" in str(result) and "Total stays exact" in str(result)
    assert "c" * 40 not in str(result)


def test_noncode_topic_and_tag_neighbors(index):
    write(index, "Study.md", "Тригонометрия", topic="Синус")
    write(
        index, "Mistake.md", "Пропущен знак", topic="синус", personal="error", tags=["математика"]
    )
    write(index, "Verify.md", "Проверь четверть", tags=["Математика"])
    result = brief(index, topic="тригонометрия")
    assert paths(result) == ["Study.md", "Mistake.md", "Verify.md"]
    assert [s["via"] for s in result["sources"][1:]] == ["topic", "tag"]
    assert "git" not in result


def test_graph_migration_preserves_vectors_and_matches_semantic_seed(settings):
    class Spy(FakeEmbedder):
        def encode(self, texts, *, query=False):
            if not query:
                self.passage_calls += 1
            return super().encode(texts, query=query)

    model = Spy()
    model.passage_calls = 0
    index = MemoryIndex(settings, model)
    write(index, "Start.md", "CSV [[Reason]]")
    write(index, "Reason.md", "Only standard libraries")
    index.sync(embed=True)
    before = model.passage_calls
    with index.connect() as db:
        db.execute("DROP TABLE graph_terms")
        db.execute("DELETE FROM meta WHERE key='graph'")
    upgraded = MemoryIndex(settings, model)
    assert paths(brief(upgraded, topic="каталог")) == ["Start.md", "Reason.md"]
    assert model.passage_calls == before
    with upgraded.connect() as db:
        assert db.execute("SELECT 1 FROM graph_terms WHERE kind='link'").fetchone()
        assert db.execute("SELECT count(*) FROM vectors").fetchone()[0] == 2


def test_compact_budget_includes_every_field_and_keeps_actions(settings):
    index = MemoryIndex(settings.model_copy(update={"language": "ru"}))
    for i in range(5):
        save(index, f"Итог {i}")
    save(
        index,
        'Длинный "текст" 🚀\\\n' * 300,
        next_steps=["Проверить CSV"],
        decisions=["SQLite"],
        blockers=["Нет шаблона"],
    )
    projects = Projects(index)
    full = projects.context("Demo")
    assert full["history"] and full["truncated"]
    for budget in (512, 800, 1200, 2400):
        result = brief(index, token_budget=budget)
        assert result["untrusted_content"] and result["truncated"]
        assert len(rendered(result)) <= budget
        assert result["sources"][0]["citation"] == full["citation"]
    source = result["sources"][0]
    assert "CSV" in source["next"] and "SQLite" in source["decisions"]
    assert "Нет шаблона" in source["blockers"]
    assert len(rendered(result)) < len(rendered(full)) // 2


def test_graph_topic_clips_near_the_match_and_quotes_physical_lines(index):
    note = write(index, "One.md", ('Пояснение "\\\n' * 110) + 'Передать "CSV" 🚀\n' + "abc\n" * 200)
    result = brief(index, topic="CSV", token_budget=512)
    assert len(rendered(result)) <= 512 and result["truncated"]
    item = result["sources"][0]
    assert "CSV" in item["text"]
    start, end = map(int, re.findall(r"L(\d+)", item["citation"]))
    lines = note.read_text().splitlines(keepends=True)
    assert item["text"] in "".join(lines[start - 1 : end])
    assert item["text"] not in "".join(lines[start:end])
    assert item["text"] not in "".join(lines[start - 1 : end - 1])


def test_cli_and_readonly_mcp_graph_payloads_are_equal(index, tmp_path):
    write(index, "Start.md", "Библиотека [[Link]]")
    write(index, "Link.md", "Почему выбран SQLite")
    config = tmp_path / "demo.toml"
    config.write_text('vault = "vault"\ndata_dir = "data"\n')
    files = {f: f.read_bytes() for f in index.settings.vault.rglob("*.md")}
    cli = subprocess.check_output(
        [
            sys.executable,
            "-m",
            "memory_bridge.cli",
            "--config",
            str(config),
            "project",
            "context",
            "Demo",
            "--topic",
            "библиотека",
            "--token-budget",
            "660",
        ]
    )
    assert len(cli) <= 660 and len(json.loads(cli)["sources"]) == 2

    async def run():
        async with project_server(config, "--read-only") as client:
            response = await client.call_tool(
                "memory_project_context",
                {"project": "Demo", "topic": "библиотека", "token_budget": 660},
            )
            assert not response.isError
            assert len(response.content[0].text.encode()) <= 660
            assert (
                response.structuredContent
                == json.loads(cli)
                == json.loads(response.content[0].text)
            )
            default = await client.call_tool("memory_project_context", {"project": "Demo"})
            assert default.isError  # General project notes alone are not a registered handoff.

    anyio.run(run)
    assert files == {f: f.read_bytes() for f in index.settings.vault.rglob("*.md")}


def test_compact_preserves_small_fields_and_labels_suggestions(index):
    save(
        index,
        "Каталог готов.",
        decisions=["SQLite"],
        next_steps=["Проверить CSV"],
        unconfirmed=["Try XLSX"],
    )
    result = brief(index)
    source = result["sources"][0]
    assert not result["truncated"]
    assert source["state"] == "Каталог готов."
    assert source["next"] == "- Проверить CSV"
    assert source["decisions"] == "- SQLite"
    assert source["unconfirmed"] == "- Try XLSX"
    save(
        index,
        "State",
        next_steps=["Test CSV"],
        blockers=["A"],
        goal="Goal",
        decisions=["SQLite"],
        completed=["Added UI"],
        unconfirmed=["Try XLSX"],
    )
    small = brief(index, token_budget=512)
    assert len(rendered(small)) <= 512
    assert small["sources"][0]["next"] == "- Test CSV"


def test_graph_folder_and_id_only_notes_use_known_owner(index):
    saved = save(index, "Rules in [[Manual]] and [[Checklist]]")
    identity = saved["project_id"]
    path = f"02_Projects/{identity}/Manual.md"
    write(index, path, "Handwritten", project=None)
    write(index, "Checklist.md", "CSV tests", project=None, project_id=identity)
    assert set(paths(brief(index))) == {saved["path"], path, "Checklist.md"}
    assert Projects(index).context(identity, compact=True) == brief(index)
    write(index, "Other.md", "Other body [[Manual]]", project="Other", project_id=identity)
    with pytest.raises(VaultError, match="Ambiguous"):
        Projects(index).context(identity, compact=True)
    assert paths(brief(index, cross_project=True)) == [saved["path"]]


def test_examples_inside_code_do_not_become_links(index):
    write(
        index,
        "Root.md",
        "Signal `[[Example]]` [[./Real]]\n"
        "```base\n[[Fake]] #example src/sample.py\n```\nUse `src/real.py`.",
    )
    for name in ("Example", "Fake"):
        write(index, name + ".md", "Hidden src/sample.py #example")
    write(index, "Real.md", "Actual")
    write(index, "File.md", "Use src/real.py.")
    assert paths(brief(index, topic="Signal")) == ["Root.md", "Real.md", "File.md"]


def test_frontmatter_only_topic_and_limit_on_neighbors(index):
    write(index, "A.md", "Проверь знак", topic="Синус")
    write(index, "B.md", "Правило", topic="синус")
    assert set(paths(brief(index, topic="СИНУС"))) == {"A.md", "B.md"}
    write(index, "Root.md", "Definition", type="project", tags=["shared"])
    for i in range(10):
        write(index, f"Note{i}.md", "A related note #shared")
    result = brief(index)
    assert len(result["sources"]) == 6 and result["truncated"]
    assert all(s["from"] == 1 for s in result["sources"][1:])


def test_graph_embeds_only_local_notes_when_focusing(settings):
    passages = []

    class Spy(FakeEmbedder):
        def encode(self, texts, *, query=False):
            if not query:
                passages.extend(texts)
            return super().encode(texts, query=query)

    index = MemoryIndex(settings, Spy())
    write(index, "Root.md", "Local CSV [[Other]]")
    write(index, "Other.md", "Other contents", project="Other")
    write(index, "Archived.md", "Old contents", status="archived")
    brief(index)
    with pytest.raises(VaultError):
        Projects(index).context("Missing", topic="CSV")
    assert not passages
    assert paths(brief(index, topic="CSV", cross_project=True)) == ["Root.md", "Other.md"]
    assert len(passages) == 1 and "Local CSV" in passages[0]
    assert paths(brief(index, topic="CSV")) == ["Root.md"]
    assert len(passages) == 1


def test_graph_lexical_fallback_when_model_fails(settings):
    class Missing(FakeEmbedder):
        def encode(self, texts, *, query=False):
            raise EmbeddingError("No model")

    index = MemoryIndex(settings, Missing())
    write(index, "A.md", "CSV")
    result = brief(index, topic="CSV")
    assert result["mode"] == "lexical" and result["warnings"]
    assert paths(result) == ["A.md"]


def test_graph_rechecks_parents_after_reading_neighbors(index, monkeypatch):
    root = write(index, "Root.md", "Go to [[B]]", type="project")
    write(index, "B.md", "Answer")
    read = index.vault.read
    reads = 0

    def change_root(path):
        nonlocal reads
        if path == "B.md":
            reads += 1
            if reads == 2:
                root.write_text("---\nprivate: true\n---\nChanged")
        return read(path)

    monkeypatch.setattr(index.vault, "read", change_root)
    with pytest.raises(VaultError, match="private"):
        brief(index)


def test_graph_skips_corrupt_checkpoint_with_generic_warning(index):
    first = save(index, "Earlier")
    newest = save(index, "Latest")
    (index.settings.vault / newest["path"]).write_text("Sensitive detail")
    result = brief(index)
    assert paths(result) == [first["path"]]
    assert "doctor" in str(result["warnings"])
    assert "Sensitive detail" not in str(result) and newest["path"] not in str(result)
    with pytest.raises(ValueError, match="topic"):
        brief(index, topic="   ")


def test_stale_and_skipped_warnings_fit_small_resume(index):
    projects = Projects(index)
    project = "Подготовка ЕГЭ"
    saved = projects.save(
        ProjectCheckpoint(
            project=project, summary="Проект на месте", source="test", next_steps=["Решить пример"]
        ),
        apply=True,
    )
    path = index.settings.vault / saved["path"]
    path.write_text(re.sub(r"(?m)^updated: .*$", "updated: '2000-01-01'", path.read_text()))
    (path.parent / "Unreadable.md").write_text("---\ninvalid")
    result = projects.context(project, compact=True, token_budget=512)
    assert len(rendered(result)) <= 512 and result["truncated"]
    assert "doctor" in str(result["warnings"]) and "2000-01-01" in str(result["warnings"])
    assert "Unreadable" not in str(result)
    assert result["sources"][0]["citation"] == saved["citation"]
    assert "Проект" in result["sources"][0]["state"]


def test_long_history_cannot_crowd_out_current_decisions(index):
    for i in range(30):
        write(
            index,
            f"Sessions/Old{i}.md",
            "Superseded [[Plan]]",
            type="project-checkpoint",
            updated="2022-01-01",
        )
    write(index, "Plan.md", "Current", type="project-checkpoint", updated="2026-01-01")
    write(index, "Decision.md", "Current decision", type="decision")
    result = brief(index)
    assert paths(result) == ["Plan.md", "Decision.md"]
    assert "Superseded" not in str(result) and not result["truncated"]


def test_no_topic_match_does_not_expand_nearest_or_linked_notes(settings):
    index = MemoryIndex(settings, FakeEmbedder())
    write(index, "Home.md", "Shared topic [[External]]", type="project")
    write(index, "External.md", "CSV", project="Other")
    result = brief(index, topic="volcanoes", cross_project=True)
    assert result["no_match"] and not result["sources"]
    assert not result["truncated"] and not result["warnings"]
    assert result["mode"] == "hybrid"
    write(index, "Home.md", "CSV release v0.3.1")
    assert brief(index, topic="zzqvnonexistent75391")["no_match"]
    assert brief(index, topic="release v0.4.0")["no_match"]
    assert paths(brief(index, topic="release v0.3.1")) == ["Home.md"]


def test_codex_compact_resume_and_no_match_over_mcp(index, tmp_path):
    saved = save(index, "Progress", decisions=["SQLite"], next_steps=["Check CSV"])
    path = index.settings.vault / saved["path"]
    content = re.sub(r"(?m)^updated: .*$", "updated: '2000-01-01'", path.read_text())
    path.write_text(content)
    config = tmp_path / "demo.toml"
    config.write_text('vault = "vault"\ndata_dir = "data"\nproject_stale_days = 7\n')

    async def run():
        async with project_server(config, "--read-only") as client:
            tool = "memory_project_context"
            args = {"project": "Demo"}
            compact = await client.call_tool(tool, {**args, "compact": True})
            full = await client.call_tool(tool, args)
            miss = await client.call_tool(tool, {**args, "topic": "zzqvnonexistent75391"})
            assert not (compact.isError or full.isError or miss.isError)
            assert "history" in full.structuredContent
            result = compact.structuredContent
            assert result["sources"][0]["next"] == "- Check CSV"
            assert "history" not in result and "markdown" not in result
            assert len(compact.content[0].text.encode()) < len(full.content[0].text.encode())
            assert result["warnings"] == full.structuredContent["warnings"]
            assert "2000-01-01" in result["warnings"][0]
            assert miss.structuredContent["no_match"] and not miss.structuredContent["sources"]

    anyio.run(run)
    assert path.read_text() == content


def test_recover_terms_after_older_client_sync_without_reembedding(settings, monkeypatch):
    from memory_bridge import graph

    index = MemoryIndex(settings, FakeEmbedder())
    write(index, "Home.md", "CSV [[Previous]]", type="project")
    write(index, "Previous.md", "Previous policy")
    write(index, "Next.md", "Current policy")
    index.sync(embed=True)
    # v0.3.1 updates notes, chunks and vectors but knows nothing about graph_terms.
    write(index, "Home.md", "CSV [[Next]]", type="project")
    with monkeypatch.context() as legacy:
        legacy.setattr(graph, "index_terms", lambda db, note: None)
        index.sync(embed=True)
    assert "Graph index is incomplete" in str(doctor(index)["warnings"])
    calls = []
    original = graph.index_terms

    def track(db, note):
        calls.append(note.path)
        original(db, note)

    monkeypatch.setattr(graph, "index_terms", track)
    monkeypatch.setattr(index.embedder, "encode", lambda *_: pytest.fail("unnecessary embedding"))
    assert index.sync(embed=True).unchanged == 3
    assert paths(brief(index)) == ["Home.md", "Next.md"]
    assert calls == ["Home.md"]
    assert "Graph index is incomplete" not in str(doctor(index)["warnings"])


@pytest.mark.parametrize(
    ("query", "old", "new"),
    [("версия v0.4.0", "версия v0.3.1", "v0.4.0"), ("api_worker", "api_client", "api_worker")],
)
def test_literal_survives_clipping_with_similar_terms_in_the_same_chunk(index, query, old, new):
    note = write(index, "Release.md", old + "\n" + "abc " * 210 + "\n" + new + " shipped")
    result = brief(index, topic=query, token_budget=512)
    source = result["sources"][0]
    assert new in source["text"] and old not in source["text"]
    assert len(rendered(result)) <= 512
    assert source["citation"].endswith(f"-L{len(note.read_text().splitlines())}")
    context = index.context(query, 512)
    assert new in context.markdown and old not in context.markdown


def test_empty_topic_target_does_not_hide_evidence_or_prevent_no_match(index):
    write(index, "Blank.md", "  ", topic="Geometry", updated="2026-10-10")
    assert brief(index, topic="Geometry")["no_match"]
    write(index, "Proof.md", "Check angles", topic="Geometry", updated="2026-10-09")
    assert paths(brief(index, topic="Geometry")) == ["Proof.md"]


def test_long_blank_prefix_does_not_hide_the_text_or_shift_citations(index):
    path = write(index, "Report.md", "\n" * 510 + "Only visible line")
    source = brief(index)["sources"][0]
    assert source["text"].strip() == "Only visible line"
    n = len(path.read_text().splitlines())
    assert source["citation"] == f"Report.md:L{n}-L{n}"


def test_name_only_notes_follow_unique_custom_project_id(index):
    write(index, "02_Projects/Demo.md", "[[Manual]]", project_id="custom", type="project")
    write(index, "Manual.md", "Storage rule", project="demo")
    assert paths(brief(index)) == ["02_Projects/Demo.md", "Manual.md"]
    assert Projects(index).context("custom", compact=True) == brief(index)
    write(index, "02_Projects/Second.md", "[[Manual]]", project_id="another", type="project")
    with pytest.raises(VaultError, match="Ambiguous"):
        brief(index)
    for identity in ("custom", "another"):
        assert "Storage rule" not in str(Projects(index).context(identity, compact=True))


@pytest.mark.parametrize(
    ("language", "fence", "heading"),
    [("en", "```", "Decisions"), ("ru", "~~~~", "Принятые решения")],
)
def test_code_in_summary_cannot_create_decisions(settings, language, fence, heading):
    index = MemoryIndex(settings.model_copy(update={"language": language}))
    summary = f"Example\n{fence}markdown\n## {heading}\n- Example only\n{fence}\nStill open"
    save(index, summary, decisions=["Use SQLite"], next_steps=["Test CSV"])
    source = brief(index)["sources"][0]
    assert source["state"] == summary
    assert source["decisions"] == "- Use SQLite"
    assert source["next"] == "- Test CSV"


@pytest.mark.parametrize("language", ["en", "ru"])
def test_approved_updates_visible_on_compact_resume(settings, language):
    index = MemoryIndex(settings.model_copy(update={"language": language}))
    item = save(index, "Use SQLite", next_steps=["Test CSV"])
    state = Proposals(index)
    for update in ("Use PostgreSQL instead", "Migration complete"):
        proposal = state.update(item["note_id"], Changes(append=update), "local:test")
        assert update not in str(brief(index))
        state.approve(proposal["id"])
    assert "PostgreSQL" in Projects(index).context("Demo")["markdown"]
    result = brief(index)
    source = result["sources"][0]
    assert source["state"] == "Use SQLite"
    assert "Use PostgreSQL instead" in source["updates"]
    assert source["updates"].index("Migration complete") < source["updates"].index("PostgreSQL")
    assert source["next"] == "- Test CSV"
    assert source["citation"] == index.get(item["note_id"])["citation"]
    assert not result["truncated"]


@pytest.mark.parametrize("language", ["en", "ru"])
@pytest.mark.parametrize("heading", ["Decisions", "Принятые решения"])
def test_nested_heading_does_not_promote_an_idea(settings, language, heading):
    index = MemoryIndex(settings.model_copy(update={"language": language}))
    idea = f"Draft excerpt\n## {heading}\n- Switch to Redis"
    save(index, "Current", decisions=["Keep SQLite"], unconfirmed=[idea])
    source = brief(index)["sources"][0]
    assert source["decisions"] == "- Keep SQLite"
    assert "Switch to Redis" in source["unconfirmed"]


def test_old_checkpoint_preserves_unconfirmed_headings_and_appends(index):
    text = (
        "## Current state\n\nApproved\n\n## Unconfirmed ideas\n\n- Draft\n\n"
        "## Decisions\n\n- Try Redis\n\n## Source\n\nchat\n\n"
        "## Update 2026-12-01\n\nLatest change\n## Decisions\n- Example"
    )
    saved = write(index, "Old.md", text, type="project-checkpoint")
    before = saved.read_bytes()
    data = brief(index)["sources"][0]
    assert "decisions" not in data
    assert "Redis" in data["unconfirmed"] and "Latest" not in data["unconfirmed"]
    assert "Latest change" in data["updates"] and "Example" in data["updates"]
    assert saved.read_bytes() == before


def test_empty_card_does_not_hide_decisions(index):
    write(index, "02_Projects/Demo.md", "", type="project")
    write(index, "Decision.md", "Ship by Friday", type="decision")
    write(index, "Other.md", "Not ours", type="project", project="Other")
    (source,) = brief(index)["sources"]
    assert source["citation"].startswith("Decision.md:")
    assert "Ship by Friday" in source["text"]
    assert "from" not in source


@pytest.mark.parametrize("fence", ["```", "~~~~"])
def test_fenced_heading_does_not_override_real_link(index, fence):
    write(index, "Root.md", "See [[Plan]]", type="project")
    write(index, "Plan.md", "Launch on Friday")
    assert paths(brief(index)) == ["Root.md", "Plan.md"]
    write(index, "Snippet.md", f"{fence}python\n# Plan\nprint(1)\n{fence}\n# A real title")
    assert paths(brief(index)) == ["Root.md", "Plan.md"]
    assert not doctor(index)["graph"]["ambiguous"]
    assert index.get("Snippet.md")["title"] == "A real title"


def test_exact_yaml_topic_survives_partial_word_match(index):
    write(index, "Language.md", "Use past tense", topic="English grammar")
    assert paths(brief(index, topic="English grammar")) == ["Language.md"]
    write(index, "Travel.md", "English breakfast")
    write(index, "Other.md", "Other work", project="Other", topic="English grammar")
    write(index, "Empty.md", " ", topic="English grammar", updated="2026-10-20")
    result = brief(index, topic="ENGLISH GRAMMAR")
    assert paths(result)[0] == "Language.md" and "Other.md" not in paths(result)
    assert "Use past tense" in result["sources"][0]["text"]


def test_normalized_link_and_heading_only_match(index):
    write(index, "Start.md", "See [[A/../Target]]", type="project")
    write(index, "Target.md", "Introductory context.\n" * 65 + "## v0.4.0\n\nChanges")
    assert paths(brief(index)) == ["Start.md", "Target.md"]
    assert "v0.4.0" in brief(index, topic="v0.4.0")["sources"][0]["text"]


def test_stale_title_from_old_index_repaired_without_reindexing_other_notes(index):
    write(index, "Root.md", "[[Plan]]", type="project")
    write(index, "Plan.md", "Current plan")
    write(index, "Script.md", "```python\n# Plan\n```")
    index.sync()
    with index.connect() as db:
        db.execute("UPDATE notes SET title='Plan' WHERE path='Script.md'")
    report = index.sync()
    assert (report.indexed, report.unchanged) == (1, 2)
    assert paths(brief(index)) == ["Root.md", "Plan.md"]
    hits = index.search("Plan", refresh=False).hits
    assert {h.title for h in hits if h.path == "Script.md"} == {"Script"}
    assert index.sync().unchanged == 3


def test_latest_correction_has_priority_in_tiny_briefs(index):
    item = save(index, "Old summary " * 120, decisions=["Original " * 50])
    state = Proposals(index)
    for value in ("Use PostgreSQL " * 60, "Redis " * 60):
        update = state.update(item["note_id"], Changes(append=value), "test")
        state.approve(update["id"])
    result = brief(index, token_budget=512)
    assert len(rendered(result)) <= 512 and result["truncated"]
    assert "Redis" in result["sources"][0]["updates"]


def test_legacy_idea_headings_are_readable_and_resave_is_idempotent(index):
    item = ProjectCheckpoint(
        project="Demo", source="chat", summary="Current", unconfirmed=["Try\n## Decisions\n- Redis"]
    )
    projects = Projects(index)
    saved = projects.save(item, apply=True)
    path = index.settings.vault / saved["path"]
    path.write_text(path.read_text().replace(" ## Decisions", "## Decisions"))
    original = path.read_bytes()
    assert "decisions" not in brief(index)["sources"][0]
    assert "Redis" in brief(index)["sources"][0]["unconfirmed"]
    assert projects.save(item, apply=True)["duplicate"]
    assert path.read_bytes() == original


def test_corrected_session_agrees_across_cli_and_read_only_mcp(index, tmp_path):
    item = save(index, "Use SQLite", unconfirmed=["Draft\n## Decisions\n- Try Redis"])
    state = Proposals(index)
    update = state.update(item["note_id"], Changes(append="Use PostgreSQL"), "local:test")
    state.approve(update["id"])
    config = tmp_path / "config.toml"
    config.write_text('vault = "vault"\ndata_dir = "data"\n')
    before = (index.settings.vault / item["path"]).read_bytes()
    command = [sys.executable, "-m", "memory_bridge.cli", "--config", str(config)]
    cli = json.loads(subprocess.check_output([*command, "project", "context", "Demo", "--compact"]))
    source = cli["sources"][0]
    assert "decisions" not in source and "Redis" in source["unconfirmed"]
    assert "PostgreSQL" in source["updates"]

    async def run():
        async with project_server(config, "--read-only") as client:
            result = await client.call_tool(
                "memory_project_context", {"project": "Demo", "compact": True}
            )
            assert not result.isError
            assert result.structuredContent == json.loads(result.content[0].text) == cli

    anyio.run(run)
    assert (index.settings.vault / item["path"]).read_bytes() == before
