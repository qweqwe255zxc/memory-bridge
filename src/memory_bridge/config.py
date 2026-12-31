from __future__ import annotations

import hashlib
import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .models import project_key


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    vault: Path
    data_dir: Path | None = None
    exclude: tuple[str, ...] = ("Private/**", "Secrets/**")
    chunk_chars: int = Field(default=1200, ge=256, le=8000)
    max_note_bytes: int = Field(default=2_000_000, ge=1024, le=20_000_000)
    embeddings: Literal["none", "sentence-transformers", "ollama"] = "none"
    semantic_min_score: float | None = Field(default=None, ge=0, le=1, strict=True)
    project_stale_days: int = Field(default=14, ge=1, le=36500, strict=True)
    language: Literal["en", "ru"] = "en"
    personal_os: bool = False
    personal_writes: bool = False
    git_repositories: dict[str, Path] = Field(default_factory=dict)
    ollama_url: str = "http://127.0.0.1:11434"
    embedding_model: str = ""
    embedding_revision: str = "1"
    model_path: Path | None = None

    @model_validator(mode="after")
    def resolve_paths(self) -> Settings:
        vault = self.vault.expanduser().resolve()
        if not vault.is_dir():
            raise ValueError(f"Vault does not exist or is not a directory: {vault}")
        key = hashlib.sha256(str(vault).encode()).hexdigest()[:16]
        base = Path(os.environ.get("XDG_DATA_HOME", "~/.local/share")).expanduser()
        data = (self.data_dir or base / "memory-bridge" / key).expanduser().resolve()
        if data == vault or data.is_relative_to(vault) or vault.is_relative_to(data):
            raise ValueError("data_dir and vault must be separate, non-nested directories")
        if self.embeddings == "ollama" and not self.embedding_model.strip():
            raise ValueError("Set embedding_model explicitly when enabling Ollama")
        if self.model_path is not None:
            object.__setattr__(self, "model_path", self.model_path.expanduser().resolve())
        repositories = {}
        for project, root in self.git_repositories.items():
            name = project_key(project)
            if not name or name in repositories:
                raise ValueError("Git repository bindings need distinct project names")
            repositories[name] = root.expanduser().resolve()
        object.__setattr__(self, "git_repositories", repositories)
        object.__setattr__(self, "vault", vault)
        object.__setattr__(self, "data_dir", data)
        return self


def load_settings(config: Path | None = None, vault: Path | None = None) -> Settings:
    config = config or Path(os.environ.get("MEMORY_BRIDGE_CONFIG", "memory-bridge.toml"))
    values = {}
    if config.is_file():
        values = tomllib.loads(config.read_text(encoding="utf-8"))
        base = config.resolve().parent
        for key in ("vault", "data_dir", "model_path"):
            if key in values:
                path = Path(values[key]).expanduser()
                values[key] = base / path
        if "git_repositories" in values:
            bindings = values["git_repositories"]
            if not isinstance(bindings, dict) or not all(
                isinstance(path, str) and path.strip() for path in bindings.values()
            ):
                raise ValueError("git_repositories must map project names to repository paths")
            values["git_repositories"] = {
                name: base / Path(path).expanduser() for name, path in bindings.items()
            }
    elif config != Path("memory-bridge.toml") or "MEMORY_BRIDGE_CONFIG" in os.environ:
        raise ValueError(f"Configuration file not found: {config}")
    if vault is not None:
        values["vault"] = vault
    elif os.environ.get("MEMORY_BRIDGE_VAULT"):
        values["vault"] = os.environ["MEMORY_BRIDGE_VAULT"]
    if "vault" not in values:
        raise ValueError("Set --vault, MEMORY_BRIDGE_VAULT, or vault in memory-bridge.toml")
    return Settings.model_validate(values)
