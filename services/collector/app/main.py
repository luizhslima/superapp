"""Coletor de pesquisa: busca páginas públicas permitidas e deposita um inbox.json."""
from __future__ import annotations

import os
from typing import List

from fastapi import FastAPI, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from .collector import Collector, Settings
from .fetch import GuardedFetcher
from .inbox import Inbox
from .policy import parse_allowed

MAX_URLS = 20

UA = os.environ.get("COLLECTOR_USER_AGENT", "superapp-collector/0.1")
ALLOWED = parse_allowed(os.environ.get("COLLECTOR_ALLOWED_HOSTS"))  # vazio = nada permitido

app = FastAPI(title="collector", version="0.1.0")
inbox = Inbox(os.environ.get("INBOX_DIR", "inbox"))
collector = Collector(Settings(allowed_hosts=ALLOWED, user_agent=UA), GuardedFetcher(UA))


class CollectIn(BaseModel):
    urls: List[str] = Field(min_length=1, max_length=MAX_URLS)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "allowed_hosts": ALLOWED}


@app.post("/v1/collect")
async def collect(body: CollectIn) -> dict:
    items = [await collector.collect_one(u) for u in body.urls]  # em série: educado com o site
    added = inbox.add(items)
    summary = [{k: i[k] for k in ("url", "status", "reason", "redacted")} for i in items]
    return {"added": added, "items": summary}


@app.get("/v1/inbox/export", response_class=PlainTextResponse)
def export_inbox(limit: int = Query(default=12, ge=1, le=30)) -> str:
    """Texto para colar na tela Sinais do app `discovery` (importação por clique)."""
    return inbox.export_text(limit)


@app.get("/v1/inbox")
def get_inbox() -> dict:
    items = inbox.load()
    return {"count": len(items), "items": items}
