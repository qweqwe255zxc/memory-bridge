from __future__ import annotations

import math
import os
import threading
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from .config import Settings

MODEL_NAME = "intfloat/multilingual-e5-small"


class EmbeddingError(RuntimeError):
    pass


class Embedder(Protocol):
    key: str

    def encode(self, texts: list[str], *, query: bool = False) -> list[list[float]]: ...


def normalize(vector: list[float]) -> list[float]:
    if not vector or len(vector) > 8192 or not all(math.isfinite(v) for v in vector):
        raise EmbeddingError("Embedding contains invalid values or dimensions")
    norm = math.hypot(*vector)
    if norm == 0 or not math.isfinite(norm):
        raise EmbeddingError("Embedding has zero or invalid norm")
    return [v / norm for v in vector]


class SentenceEmbedder:
    def __init__(self, settings: Settings):
        self.path = settings.model_path
        self.key = f"sentence-e5:{self.path}:{settings.embedding_revision}:query-passage-v1"
        self._model = None
        self._lock = threading.Lock()

    def encode(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        if self.path is None or not self.path.is_dir():
            raise EmbeddingError("Local model missing. Run: memory model-download")
        try:
            with self._lock:
                if self._model is None:
                    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
                    from sentence_transformers import SentenceTransformer

                    self._model = SentenceTransformer(
                        str(self.path),
                        device="cpu",
                        local_files_only=True,
                        trust_remote_code=False,
                        model_kwargs={"use_safetensors": True},
                    )
                prefix = "query: " if query else "passage: "
                vectors = self._model.encode(
                    [prefix + text for text in texts],
                    normalize_embeddings=True,
                    batch_size=16,
                    show_progress_bar=False,
                ).tolist()
                return [normalize(v) for v in vectors]
        except EmbeddingError:
            raise
        except Exception as exc:
            raise EmbeddingError(f"Local embedding failed ({type(exc).__name__})") from exc


class OllamaEmbedder:
    def __init__(self, settings: Settings):
        url = urlsplit(settings.ollama_url)
        if (
            url.scheme != "http"
            or url.hostname not in ("127.0.0.1", "::1")
            or url.username
            or url.password
            or url.query
            or url.fragment
            or url.path not in ("", "/")
        ):
            raise ValueError("Ollama URL must be a loopback IP HTTP endpoint")
        self.url = settings.ollama_url.rstrip("/") + "/api/embed"
        self.model = settings.embedding_model
        if "cloud" in self.model.casefold():
            raise ValueError("Cloud Ollama models are not supported")
        self.key = f"ollama:{self.url}:{self.model}:{settings.embedding_revision}"

    def encode(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        try:
            with httpx.Client(timeout=60, trust_env=False, follow_redirects=False) as client:
                response = client.post(
                    self.url, json={"model": self.model, "input": texts, "truncate": False}
                )
                response.raise_for_status()
                vectors = response.json()["embeddings"]
            if len(vectors) != len(texts):
                raise EmbeddingError("Embedding count mismatch")
            return [normalize([float(x) for x in vector]) for vector in vectors]
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            raise EmbeddingError("Local Ollama embedding request failed") from exc


def make_embedder(settings: Settings) -> Embedder | None:
    if settings.embeddings == "sentence-transformers":
        return SentenceEmbedder(settings)
    if settings.embeddings == "ollama":
        return OllamaEmbedder(settings)
    return None


def download_model(destination: str) -> str:
    """Only this explicit operation downloads files; no note content is sent."""
    from huggingface_hub import HfApi, snapshot_download

    revision = HfApi().model_info(MODEL_NAME).sha
    snapshot_download(
        MODEL_NAME,
        revision=revision,
        local_dir=destination,
        allow_patterns=["*.json", "*.safetensors", "*.model", "1_Pooling/*"],
    )
    return revision
