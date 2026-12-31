from __future__ import annotations

import os
from pathlib import Path

import pytest

from memory_bridge.config import Settings
from memory_bridge.index import MemoryIndex
from memory_bridge.projects import Projects


@pytest.mark.skipif(
    not os.environ.get("MEMORY_BRIDGE_TEST_MODEL"), reason="Local model not requested"
)
@pytest.mark.parametrize(
    "query",
    [
        "Что сделать для лучшего обобщения нейронной сети?",
        "How do I improve generalization of a neural network?",
    ],
)
def test_real_offline_multilingual_semantic_search(tmp_path: Path, monkeypatch, query: str):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    monkeypatch.setenv("HF_HUB_DISABLE_TELEMETRY", "1")
    root = tmp_path / "vault"
    root.mkdir()
    (root / "Study.md").write_text(
        "---\nid: study\nproject: Demo\n---\n# Обучение\n"
        "Переобучение нейросети: применить регуляризацию, dropout и раннюю остановку.\n"
    )
    (root / "Food.md").write_text("---\nid: food\n---\n# Еда\nРецепт борща и пирогов.\n")
    settings = Settings(
        vault=root,
        data_dir=tmp_path / "data",
        embeddings="sentence-transformers",
        model_path=Path(os.environ["MEMORY_BRIDGE_TEST_MODEL"]),
    )
    lexical = MemoryIndex(settings.model_copy(update={"embeddings": "none"}))
    assert not lexical.search(query).hits
    index = MemoryIndex(settings)
    report = index.sync(embed=True)
    assert not report.warnings
    result = index.search(query)
    assert result.mode == "hybrid" and not result.warnings
    assert result.hits[0].note_id == "study"
    with (root / "Study.md").open("a") as stream:
        stream.write("\nОбновление материала.\n")
    refreshed = index.search(query)
    assert refreshed.mode == "hybrid" and not refreshed.warnings
    assert refreshed.hits[0].note_id == "study"
    assert "Обновление" in refreshed.hits[0].text
    with (root / "Study.md").open("a") as stream:
        stream.write("\n[[Practice]]\n")
    (root / "Practice.md").write_text("---\nproject: Demo\n---\nПроверь метрики на новых данных.")
    focused = Projects(index).context("Demo", topic=query)
    assert focused["mode"] == "hybrid" and not focused["warnings"]
    first, second = focused["sources"]
    # E5 may prefer the example for one language. Either endpoint should
    # recover the other with the correct edge and evidence.
    by_file = {s["citation"].split(":L")[0]: s["text"] for s in (first, second)}
    assert "dropout" in by_file["Study.md"]
    assert "Проверь метрики" in by_file["Practice.md"]
    assert second["from"] == 1
    assert second["via"] == ("link" if first["citation"].startswith("Study.md:") else "backlink")
    for missing in ("zzqvnonexistent75391", "Цвета флага Норвегии", "нейросеть v9.8.7"):
        assert not index.search(missing).hits
        brief = Projects(index).context("Demo", topic=missing)
        assert brief["no_match"] and brief["sources"] == []
