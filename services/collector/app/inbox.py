"""Arquivo de entrada (inbox): o coletor só deposita; quem importa é o app, por clique.

Assim nenhum app combina dados sensíveis com saída de rede (ADR-011).
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from typing import List

MAX_ITEMS = 500


class Inbox:
    def __init__(self, directory: str) -> None:
        self.dir = directory
        self.path = os.path.join(directory, "inbox.json")

    def load(self) -> List[dict]:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return data.get("items", []) if data.get("version") == 1 else []
        except (OSError, ValueError):
            return []

    def add(self, items: List[dict]) -> int:
        """Acrescenta só itens ok e novos (por sha256). Devolve quantos entraram."""
        cur = self.load()
        seen = {i.get("sha256") for i in cur}
        new = []
        for it in items:
            if it.get("status") == "ok" and it.get("sha256") and it["sha256"] not in seen:
                seen.add(it["sha256"])
                new.append(it)
        merged = (cur + new)[-MAX_ITEMS:]
        os.makedirs(self.dir, exist_ok=True)
        doc = {
            "version": 1,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "items": merged,
        }
        fd, tmp = tempfile.mkstemp(dir=self.dir, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)  # escrita atômica
        return len(new)
