from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import Settings
from .index import MemoryIndex
from .models import SearchFilters
from .proposals import Proposals
from .vault import VaultError

_bearer = HTTPBearer(auto_error=False)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    filters: SearchFilters | None = None
    limit: int = Field(default=8, ge=1, le=50)


class ContextRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=2000)
    token_budget: int = Field(default=3000, ge=256, le=16000)


def create_app(settings: Settings, token: str) -> FastAPI:
    if len(token) < 32:
        raise ValueError("API token must contain at least 32 characters")
    index = MemoryIndex(settings)
    state = Proposals(index)

    def authenticate(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    ) -> None:
        if credentials is None or not secrets.compare_digest(credentials.credentials, token):
            raise HTTPException(status_code=401, detail="Unauthorized")

    app = FastAPI(
        title="Memory Bridge",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        dependencies=[Depends(authenticate)],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"])

    @app.post("/search")
    def search(request: SearchRequest):
        try:
            return index.search(request.query, request.limit, request.filters)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/notes/{note_id:path}")
    def get(note_id: str):
        try:
            return index.get(note_id)
        except VaultError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/context")
    def context(request: ContextRequest):
        return index.context(request.topic, request.token_budget)

    @app.get("/recent")
    def recent(limit: int = 10):
        if not 1 <= limit <= 50:
            raise HTTPException(status_code=422, detail="limit must be 1–50")
        return index.recent(limit)

    @app.get("/projects")
    def projects():
        return index.projects()

    @app.get("/conflicts")
    def conflicts():
        return state.conflicts()

    return app
