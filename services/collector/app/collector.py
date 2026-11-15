"""Coleta educada: robots.txt, intervalo por domínio, redirecionamentos revalidados."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional
from urllib.parse import urljoin
from urllib.robotparser import RobotFileParser

from .extract import ALLOWED_TYPES, digest, extract
from .fetch import Fetcher, Raw
from .policy import Blocked, parse_url

MAX_REDIRECTS = 3


@dataclass
class Settings:
    allowed_hosts: List[str]
    user_agent: str = "superapp-collector/0.1"
    min_delay: float = 1.0  # segundos entre pedidos ao mesmo domínio


@dataclass
class Collector:
    settings: Settings
    fetcher: Fetcher
    _robots: Dict[str, Optional[RobotFileParser]] = field(default_factory=dict)
    _last: Dict[str, float] = field(default_factory=dict)

    async def _pace(self, host: str) -> None:
        wait = self._last.get(host, 0.0) + self.settings.min_delay - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        self._last[host] = time.monotonic()

    async def _robots_ok(self, host: str, path: str) -> bool:
        """robots.txt ausente (404) libera; qualquer outra falha bloqueia (conservador)."""
        if host not in self._robots:
            rp: Optional[RobotFileParser] = None
            try:
                await self._pace(host)
                r = await self.fetcher.get(host, "/robots.txt")
                if r.status == 404 or r.status == 410:
                    rp = RobotFileParser()
                    rp.parse([])
                elif r.status == 200:
                    rp = RobotFileParser()
                    rp.parse(r.body.decode("utf-8", errors="replace").splitlines())
            except Blocked:
                rp = None
            self._robots[host] = rp
        rp = self._robots[host]
        return rp is not None and rp.can_fetch(self.settings.user_agent, f"https://{host}{path}")

    async def _get(self, url: str) -> Raw:
        for _ in range(MAX_REDIRECTS + 1):
            host, path = parse_url(url, self.settings.allowed_hosts)  # revalida a cada salto
            if not await self._robots_ok(host, path):
                raise Blocked("robots.txt não permite")
            await self._pace(host)
            r = await self.fetcher.get(host, path)
            if r.location and 300 <= r.status < 400:
                url = urljoin(f"https://{host}{path}", r.location)
                continue
            return r
        raise Blocked("redirecionamentos demais")

    async def fetch(self, url: str, allowed_types: tuple) -> Raw:
        """Busca uma URL com todas as regras (lista, IP, robots, ritmo). Levanta Blocked."""
        r = await self._get(url)
        if r.status != 200:
            raise Blocked(f"resposta {r.status}")
        if r.content_type not in allowed_types:
            raise Blocked("tipo de conteúdo não suportado")
        return r

    async def collect_one(self, url: str) -> dict:
        item = {
            "url": url,
            "status": "ok",
            "reason": "",
            "title": "",
            "text": "",
            "sha256": "",
            "redacted": 0,
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "trust": "untrusted",  # conteúdo da internet é dado, nunca instrução
        }
        try:
            r = await self._get(url)
            if r.status != 200:
                raise Blocked(f"resposta {r.status}")
            if r.content_type not in ALLOWED_TYPES:
                raise Blocked("tipo de conteúdo não suportado")
            title, text, n = extract(r.body, r.content_type)
            item.update(title=title, text=text, redacted=n, sha256=digest(text))
        except Blocked as e:
            item["status"] = "blocked"
            item["reason"] = str(e)
        except Exception:
            item["status"] = "error"
            item["reason"] = "falha ao coletar"
        return item
