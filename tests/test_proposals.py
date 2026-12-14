from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from memory_bridge.index import MemoryIndex
from memory_bridge.proposals import Changes, Proposals
from memory_bridge.vault import VaultError

from .conftest import write_note


def test_proposal_preview_approval_history_and_backup(index: MemoryIndex):
    state = Proposals(index)
    proposal = state.propose("Testing SQLite", "user:confirmed", "Catalog progress", ["catalog"])
    assert not list(index.settings.vault.rglob("*.md"))
    assert "Testing SQLite" in state.preview(proposal["id"])["diff"]
    approved = state.approve(proposal["id"])
    assert approved["status"] == "applied"
    assert index.search("SQLite").hits
    assert [h["action"] for h in state.history(proposal["id"])] == [
        "proposed",
        "prepared",
        "applied",
    ]
    assert list((index.data / "backups").glob("*.zip"))
    assert state.approve(proposal["id"])["status"] == "applied"
    assert len(list(index.settings.vault.rglob("*.md"))) == 1


def test_pending_proposals_deduplicate(index: MemoryIndex):
    state = Proposals(index)
    one = state.propose("Export CSV", "user")
    two = state.propose("Export CSV", "user")
    assert one["id"] == two["id"]
    assert len(state.list()) == 1


def test_update_preserves_progress_and_history(index: MemoryIndex):
    write_note(index.settings.vault, text="Indexed the catalog.")
    state = Proposals(index)
    proposal = state.update("learning", Changes(append="Added SQLite and CSV support."), "user")
    assert "CSV" not in index.get("learning")["text"]
    state.approve(proposal["id"])
    note = index.get("learning")
    assert "the catalog" in note["text"] and "CSV" in note["text"]
    prepared = state.history(proposal["id"])[1]
    assert "CSV" not in prepared["before_content"] and "CSV" in prepared["after_content"]


def test_stale_update_is_never_applied(index: MemoryIndex):
    file = write_note(index.settings.vault)
    state = Proposals(index)
    proposal = state.update("learning", Changes(append="New"), "user")
    file.write_text(file.read_text() + "\nUser edit in Obsidian\n")
    before = file.read_bytes()
    with pytest.raises(VaultError, match="changed"):
        state.approve(proposal["id"])
    assert file.read_bytes() == before
    assert state.get(proposal["id"])["status"] == "pending"


def test_rejection_and_candidate_conflicts(index: MemoryIndex):
    write_note(index.settings.vault)
    state = Proposals(index)
    proposal = state.propose("Testing SQLite and CSV export.", "ai:unverified")
    assert proposal["payload"]["possible_conflict"]
    assert proposal["payload"]["possible_duplicate"]
    assert state.conflicts()
    state.reject(proposal["id"])
    with pytest.raises(ValueError):
        state.approve(proposal["id"])


def test_concurrent_approvals_only_create_one_file(index: MemoryIndex):
    identity = Proposals(index).propose("Concurrent", "user")["id"]

    def approve():
        return Proposals(MemoryIndex(index.settings)).approve(identity)["status"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert list(pool.map(lambda _: approve(), range(3))) == ["applied"] * 3
    assert len(list(index.settings.vault.rglob("*.md"))) == 1


def test_crash_recovery_after_file_write(index: MemoryIndex, monkeypatch):
    state = Proposals(index)
    identity = state.propose("Recovery SQLite", "user")["id"]
    original = state._mark_applied

    def crash(_):
        raise RuntimeError("simulated process crash")

    monkeypatch.setattr(state, "_mark_applied", crash)
    with pytest.raises(RuntimeError):
        state.approve(identity)
    assert state.get(identity)["status"] == "applying"
    monkeypatch.setattr(state, "_mark_applied", original)
    assert state.approve(identity)["status"] == "applied"
    assert len(list(index.settings.vault.rglob("*.md"))) == 1


def test_crash_recovery_before_file_write(index: MemoryIndex, monkeypatch):
    state = Proposals(index)
    identity = state.propose("Recovery SQLite", "user")["id"]
    original = index.vault.write_atomic

    def crash(*_, **__):
        raise RuntimeError("simulated process crash")

    monkeypatch.setattr(index.vault, "write_atomic", crash)
    with pytest.raises(RuntimeError):
        state.approve(identity)
    monkeypatch.setattr(index.vault, "write_atomic", original)
    assert state.approve(identity)["status"] == "applied"


def test_proposal_input_validation(index: MemoryIndex):
    state = Proposals(index)
    with pytest.raises(ValueError):
        state.propose("fact", "")
    with pytest.raises(ValueError):
        Changes(text="a", append="b")
    with pytest.raises(ValueError):
        Changes()
    with pytest.raises(ValueError):
        Changes(tags=["bad\ntag"])
    with pytest.raises(ValueError):
        Changes(confidence=1.1)


def test_conflict_tools_do_not_leak_newly_private_candidates(index: MemoryIndex):
    file = write_note(index.settings.vault)
    state = Proposals(index)
    state.propose("Testing SQLite and CSV export.", "user")
    assert state.conflicts()
    file.write_text(file.read_text().replace("sensitivity: personal", "sensitivity: secret"))
    assert state.conflicts() == []
