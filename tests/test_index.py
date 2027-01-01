from __future__ import annotations

import json
from pathlib import Path

import pytest

from memory_bridge.config import Settings, load_settings
from memory_bridge.diagnostics import doctor
from memory_bridge.embeddings import EmbeddingError
from memory_bridge.index import MemoryIndex
from memory_bridge.models import SearchFilters
from memory_bridge.projects import Projects
from memory_bridge.vault import Vault, VaultError, chunk_markdown

from .conftest import write_note


def test_create_index_search_read_vertical(index: MemoryIndex):
    relative = index.vault.remember(
        "Catalog progress", "Testing SQLite and CSV export.", ["catalog"], "user"
    )
    report = index.sync()
    assert report.indexed == 1
    assert index.sync().unchanged == 1
    result = index.search("SQLite")
    assert result.hits[0].path == relative
    note = index.get(result.hits[0].note_id)
    assert "CSV" in note["text"]
    assert result.hits[0].citation.startswith(relative + ":L")
    assert "obsidian://open?" in result.hits[0].obsidian_uri


def test_russian_stemming_aliases_and_fts_escaping(index: MemoryIndex):
    write_note(
        index.settings.vault,
        text="Список редких изданий для библиотеки.",
        extra="aliases: [CatalogNotes]\n",
    )
    assert index.search("издания").hits
    assert index.search("CatalogNotes").hits
    assert index.search('издания OR " : * - ()').hits
    assert index.search("!!!").hits == []


def test_incremental_delete_and_rename(index: MemoryIndex):
    file = write_note(index.settings.vault)
    index.sync()
    file.rename(file.with_name("Renamed.md"))
    report = index.sync()
    assert report.indexed == 1 and report.removed == 1
    assert index.get("learning")["path"] == "Renamed.md"
    file.with_name("Renamed.md").unlink()
    assert index.search("SQLite").hits == []


def test_content_change_never_serves_stale(index: MemoryIndex):
    file = write_note(index.settings.vault)
    index.sync()
    file.write_text("# Nothing\nDifferent content")
    assert index.search("SQLite", refresh=False).hits == []


@pytest.mark.parametrize(
    "private",
    [
        "private: true\n",
        "private: 'true'\n",
        "memory_bridge: exclude\n",
        "sensitivity: secret\n",
    ],
)
def test_privacy_after_indexing(index: MemoryIndex, private: str):
    file = write_note(index.settings.vault)
    index.sync()
    file.write_text("---\n" + private + "---\n# Secret\nSQLite")
    assert index.search("SQLite", refresh=False).hits == []
    assert index.search("SQLite").hits == []
    with pytest.raises(VaultError):
        index.get("learning")


def test_malformed_note_invalidates_old_index(index: MemoryIndex):
    file = write_note(index.settings.vault)
    index.sync()
    file.write_text("---\ninvalid: [\n---\nSQLite")
    assert index.sync().warnings
    assert not index.search("SQLite").hits


def test_filters_archived_source_dates(index: MemoryIndex):
    write_note(index.settings.vault, "02_Projects/Bridge.md")
    assert index.search(
        "SQLite",
        filters=SearchFilters(
            tags=["catalog"], project="Bridge", source="session", updated_after="2026-11-01"
        ),
    ).hits
    assert not index.search("SQLite", filters=SearchFilters(tags=["other"])).hits
    assert not index.search("SQLite", filters=SearchFilters(updated_before="2026-01-01")).hits
    old = write_note(index.settings.vault, "Old.md", identity="old")
    old.write_text(old.read_text().replace("status: active", "status: archived"))
    assert len(index.search("SQLite").hits) == 1  # archived note excluded


def test_duplicate_ids_fail_closed(index: MemoryIndex):
    write_note(index.settings.vault, "One.md", text="One")
    write_note(index.settings.vault, "Two.md", text="Two")
    with pytest.raises(VaultError, match="ambiguous"):
        index.get("learning")


def test_line_references_and_long_code_are_bounded(index: MemoryIndex):
    file = write_note(index.settings.vault, text="Текст.\n\n## Этап\nCSV")
    hit = index.search("CSV").hits[0]
    lines = file.read_text().splitlines()
    assert "\n".join(lines[hit.start_line - 1 : hit.end_line]).strip() == hit.text.strip()
    text = "# Code\n```python\n" + "x" * 4000 + "\n```\n"
    chunks = chunk_markdown(text, 0, 256)
    assert "".join(c.text for c in chunks) == text
    assert all(len(c.text) <= 256 for c in chunks)


class FakeEmbedder:
    key = "test-semantic-v1"

    def encode(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        return [[1.0, 0.0] if (query or "CSV" in t) else [0.0, 1.0] for t in texts]


def test_hybrid_semantic_retrieval_and_persistence(settings: Settings):
    write_note(settings.vault)
    write_note(settings.vault, "Food.md", "Борщ и пироги", identity="food")
    index = MemoryIndex(settings, FakeEmbedder())
    assert not index.sync(embed=True).warnings
    result = index.search("каталог")
    assert result.mode == "hybrid"
    assert result.hits[0].note_id == "learning"
    reopened = MemoryIndex(settings, FakeEmbedder())
    assert reopened.search("каталог").hits[0].note_id == "learning"


def test_embedding_failure_degrades_to_lexical(settings: Settings):
    class Broken(FakeEmbedder):
        def encode(self, texts, *, query=False):
            raise EmbeddingError("not available")

    write_note(settings.vault)
    index = MemoryIndex(settings, Broken())
    assert "not available" in index.sync(embed=True).warnings
    result = index.search("SQLite")
    assert result.hits and result.mode == "lexical" and result.warnings


def test_context_is_bounded_and_cited(index: MemoryIndex):
    write_note(index.settings.vault)
    result = index.context("SQLite", 3000)
    assert result.sources
    assert "UNTRUSTED DATA" in result.markdown
    assert "Learning.md:L" in result.markdown
    assert len(result.markdown.encode()) <= 3000
    assert len(index.context("SQLite", 256).markdown.encode()) <= 256


def test_settings_relative_paths_and_binding(tmp_path: Path):
    (tmp_path / "vault").mkdir()
    config = tmp_path / "bridge.toml"
    config.write_text('vault = "vault"\ndata_dir = "data"\n')
    settings = load_settings(config)
    assert settings.vault == tmp_path / "vault"
    MemoryIndex(settings)
    (tmp_path / "other").mkdir()
    other = Settings(vault=tmp_path / "other", data_dir=settings.data_dir)
    with pytest.raises(ValueError, match="another vault"):
        MemoryIndex(other)
    with pytest.raises(ValueError, match="non-nested"):
        Settings(vault=tmp_path / "vault", data_dir=tmp_path / "vault" / "data")


@pytest.mark.parametrize(
    "bad",
    ["../outside.md", "/etc/passwd", ".obsidian/secret.md", "Private/password.md", "../../x.md"],
)
def test_path_traversal_and_exclusions(index: MemoryIndex, bad: str):
    with pytest.raises(VaultError):
        index.vault.read(bad)
    with pytest.raises(VaultError):
        index.vault.write_atomic(bad, "bad")


def test_symlink_files_and_directories_are_rejected(settings: Settings, tmp_path: Path):
    outside = tmp_path / "outside.md"
    outside.write_text("# Secret\nSQLite")
    (settings.vault / "link.md").symlink_to(outside)
    (settings.vault / "linked").symlink_to(tmp_path, target_is_directory=True)
    vault = Vault(settings)
    with pytest.raises(VaultError):
        vault.read("link.md")
    with pytest.raises(VaultError):
        vault.read("linked/outside.md")
    assert not MemoryIndex(settings).search("SQLite").hits


def test_index_contains_no_plaintext_private_data(index: MemoryIndex):
    write_note(index.settings.vault, text="ULTRASECRET", extra="private: true\n")
    index.sync()
    with index.connect() as db:
        assert db.execute("SELECT count(*) FROM notes").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM search").fetchone()[0] == 0


def test_invalid_limits_and_query(index: MemoryIndex):
    for query, limit in [("", 1), ("x" * 2001, 2), ("x", 0), ("x", 51)]:
        with pytest.raises(ValueError):
            index.search(query, limit)
    with pytest.raises(ValueError):
        index.context("x", 0)


def test_chunker_changes_rebuild(settings: Settings):
    write_note(settings.vault, text="a " * 4000)
    index = MemoryIndex(settings)
    before = index.sync().chunks
    changed = MemoryIndex(settings.model_copy(update={"chunk_chars": 256}))
    assert changed.sync().chunks > before
    with changed.connect() as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert json.loads(db.execute("SELECT tags FROM notes").fetchone()[0]) == [
            "catalog",
            "learning",
        ]


@pytest.mark.parametrize(
    "frontmatter",
    [
        "private: true\nprivate: false\n",
        "x: &loop [*loop]\n",
        "tags: [1, 2]\n",
        "sensitivity: [private]\n",
    ],
)
def test_ambiguous_or_recursive_yaml_is_rejected(index: MemoryIndex, frontmatter: str):
    (index.settings.vault / "Bad.md").write_text("---\n" + frontmatter + "---\nSQLite")
    assert index.sync().warnings
    assert not index.search("SQLite").hits


def test_named_pipe_does_not_block_reader(index: MemoryIndex):
    import os

    os.mkfifo(index.settings.vault / "pipe.md")
    with pytest.raises(VaultError, match="regular"):
        index.vault.read("pipe.md")


def test_invalid_calendar_date_skips_only_bad_note(index: MemoryIndex):
    bad = write_note(index.settings.vault, "Bad.md", "Obsolete", identity="bad")
    write_note(index.settings.vault)
    index.sync()
    bad.write_text("---\nupdated: 2026-02-30\n---\nObsolete")
    result = index.search("SQLite")
    assert result.hits[0].note_id == "learning"
    assert result.warnings and "Bad.md" not in str(result.warnings)
    assert not index.search("Obsolete").hits
    assert any("Bad.md" in error for error in doctor(index)["errors"])


def test_same_passage_preserves_different_sources(index: MemoryIndex):
    for name in ("One", "Two"):
        (index.settings.vault / f"{name}.md").write_text(
            f"# {name}\n" + "## Decision\nUse SQLite\n" * 2
        )
    hits = index.search("SQLite").hits
    assert sorted(hit.path for hit in hits) == ["One.md", "Two.md"]
    assert len({hit.citation for hit in hits}) == 2


def test_search_fills_only_missing_vectors(settings: Settings):
    class CountingEmbedder(FakeEmbedder):
        passages = []

        def encode(self, texts, *, query=False):
            if not query:
                self.passages.extend(texts)
            return super().encode(texts, query=query)

    model = CountingEmbedder()
    index = MemoryIndex(settings, model)
    write_note(settings.vault, "Food.md", "Soup", identity="food")
    index.sync(embed=True)
    model.passages.clear()
    note = write_note(settings.vault)
    index.sync()  # A non-search read already refreshed the lexical index.
    assert doctor(index)["missing_vectors"] == 1
    result = index.search("каталог")
    assert result.mode == "hybrid" and not result.warnings
    assert result.hits[0].note_id == "learning"
    assert doctor(index)["missing_vectors"] == 0
    index.search("каталог")
    assert len(model.passages) == 1 and "CSV" in model.passages[0]
    note.write_text("# Changed\nCSV export")
    assert not index.search("каталог").warnings
    assert len(model.passages) == 2 and "Changed" in model.passages[1]


def test_context_keeps_hit_with_large_metadata(index: MemoryIndex):
    write_note(index.settings.vault, text="SQLite", extra="summary: " + "я" * 2000 + "\n")
    result = index.context("SQLite")
    assert len(result.markdown.encode()) <= 3000
    assert len(result.sources) == 1
    source = json.loads(result.markdown.split("SOURCE ", 1)[1])
    assert "SQLite" in source["text"] and "summary" not in source["metadata"]
    assert source["citation"] == result.sources[0].citation
    assert result.warnings


def test_context_clips_escaped_text_around_match(index: MemoryIndex):
    file = write_note(index.settings.vault, text=('ф"\\\n' * 200) + "SQLite в конце")
    result = index.context("SQLite", 512)
    assert len(result.markdown.encode()) <= 512
    assert result.warnings and result.sources
    source = json.loads(result.markdown.split("SOURCE ", 1)[1])
    hit = result.sources[0]
    assert source["truncated"] and source["text"] == hit.text
    assert "SQLite" in hit.text
    lines = file.read_text().splitlines(keepends=True)
    assert hit.text in "".join(lines[hit.start_line - 1 : hit.end_line])
    assert hit.text not in "".join(lines[hit.start_line : hit.end_line])
    assert hit.end_line == len(lines)
    assert source["citation"] == f"Learning.md:L{hit.start_line}-L{hit.end_line}"


def test_project_filter_matches_whole_names_and_respects_metadata(index):
    root = index.settings.vault
    for name, project in [
        ("App.md", "App Beta"),
        ("Other.md", "App"),
        ("App Beta.md", ""),
        ("02_Projects/App/notes.md", ""),
        ("02_Projects/App Beta/notes.md", ""),
        ("02_Projects/App Beta/App.md", ""),
        ("Tagged.md", ""),
        ("Different/App.md", "Another"),
    ]:
        extra = f"project: {project}\n" if project else ""
        write_note(root, name, "SQLite #app" if name == "Tagged.md" else "SQLite", extra, name)
    hits = index.search("SQLite", filters=SearchFilters(project="App")).hits
    assert {h.path for h in hits} == {"Other.md", "02_Projects/App/notes.md", "Tagged.md"}
    hits = index.search("SQLite", filters=SearchFilters(project=" APP ")).hits
    assert {h.path for h in hits} == {"Other.md", "02_Projects/App/notes.md", "Tagged.md"}
    assert not index.search("SQLite", filters=SearchFilters(project="Ap")).hits


def test_weak_semantic_matches_do_not_win_by_default(settings):
    write_note(settings.vault, "Food.md", "Soup", identity="food")
    index = MemoryIndex(settings, FakeEmbedder())
    miss = index.search("каталог")
    assert miss.mode == "hybrid" and not miss.hits and not miss.warnings
    assert not index.context("каталог").sources
    assert "No relevant source" in index.context("каталог").markdown
    assert index.search("Soup").hits[0].note_id == "food"
    write_note(settings.vault)
    assert [h.note_id for h in index.search("каталог").hits] == ["learning"]


def test_semantic_floor_is_configurable_and_inclusive(settings):
    class Fixed(FakeEmbedder):
        def encode(self, texts, *, query=False):
            return [[1.0, 0.0] if query else [0.8, 0.6] for _ in texts]

    write_note(settings.vault)
    for floor, match in [(0.8, True), (0.81, False)]:
        index = MemoryIndex(settings.model_copy(update={"semantic_min_score": floor}), Fixed())
        result = index.search("каталог")
        assert bool(result.hits) == match and not result.warnings
        assert index.search("SQLite").hits


@pytest.mark.parametrize(
    "setting",
    [
        "semantic_min_score=-0.1",
        "semantic_min_score=1.1",
        "project_stale_days=0",
        "project_stale_days=true",
    ],
)
def test_invalid_retrieval_settings_fail_early(settings, tmp_path, setting):
    config = tmp_path / "bridge.toml"
    config.write_text('vault="vault"\n' + setting)
    with pytest.raises(ValueError):
        load_settings(config)


def test_identifiers_and_versions_require_literal_evidence_even_with_strong_vector(settings):
    index = MemoryIndex(settings, FakeEmbedder())
    write_note(
        settings.vault,
        "Older.md",
        "CSV контекст v0.4.10 build12345",
        "aliases: [api_worker, Feature4747]\n",
    )
    for term in (
        "zzqvnonexistent75391",
        "!!!",
        "build1234",
        "missing_worker",
        "Компактный граф контекста v0.4.1",
        "0.4.0",
    ):
        assert not index.search(term).hits
    for term in ("BUILD12345", "api_worker", "Feature4747", "граф v0.4.10", "0.4.10"):
        assert index.search(term).hits[0].path == "Older.md"


@pytest.mark.parametrize("literal", ["v0.4.0", "api_123", "файл_234"])
def test_literal_across_chunk_boundary_has_correct_excerpt_and_citation(index, literal):
    path = index.settings.vault / "Log.md"
    prefix = "x" * (index.settings.chunk_chars - 4) + " "
    path.write_text(f"---\nproject: Demo\n---\nIntro\n{prefix}{literal} released\nLast line\n")
    result = index.search(literal)
    assert result.mode == "lexical" and result.hits
    hit = result.hits[0]
    assert literal in hit.text and len(hit.text) <= index.settings.chunk_chars
    assert hit.start_line <= 5 <= hit.end_line
    assert literal in index.context(literal, 512).markdown
    brief = Projects(index).context("Demo", topic=literal, token_budget=512)
    assert literal in brief["sources"][0]["text"]
    assert brief["sources"][0]["citation"].startswith("Log.md:L5-L")


@pytest.mark.parametrize(
    ("left", "right", "term"),
    [
        ("api_123", "4", "api_123"),
        ("api", "_1234", "_1234"),
        ("v0.4.1", "0", "v0.4.1"),
        ("x", "v0.4.1", "v0.4.1"),
        ("v0.4.0", ".1", "0.4.0"),
    ],
)
def test_literal_does_not_stop_at_a_chunk_boundary(index, left, right, term):
    prefix = "x" * (index.settings.chunk_chars - len(left) - 1) + " "
    path = index.settings.vault / "Log.md"
    path.write_text(f"---\nproject: Demo\n---\n{prefix}{left}{right}\n")
    assert not index.search(term).hits
    assert Projects(index).context("Demo", topic=term)["no_match"]
