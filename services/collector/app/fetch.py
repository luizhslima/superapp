"""Transporte: resolve o DNS, confere TODOS os IPs e conecta no IP validado (anti-rebinding)."""
from __future__ import annotations

import asyncio
import socket
from dataclasses import dataclass
from typing import Optional, Protocol

import httpx

from .policy import Blocked, ip_public


@dataclass
class Raw:
    status: int
    content_type: str
    body: bytes
    location: Optional[str] = None


class Fetcher(Protocol):
    async def get(self, host: str, path: str) -> Raw: ...


class GuardedFetcher:
    def __init__(self, user_agent: str, max_bytes: int = 1 << 20, timeout: float = 10.0) -> None:
        self.ua = user_agent
        self.max_bytes = max_bytes
        self.timeout = timeout

    async def get(self, host: str, path: str) -> Raw:
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError:
            raise Blocked("dns falhou")
        ips = sorted({i[4][0] for i in infos})
        if not ips or not all(ip_public(ip) for ip in ips):
            raise Blocked("endereço não público")
        ip = ips[0]
        netloc = f"[{ip}]" if ":" in ip else ip
        headers = {
            "Host": host,
            "User-Agent": self.ua,
            "Accept": "text/html,text/plain;q=0.9",
        }
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False, trust_env=False) as c:
            # SNI e verificação do certificado seguem o nome do site, não o IP.
            async with c.stream(
                "GET", f"https://{netloc}{path}", headers=headers, extensions={"sni_hostname": host}
            ) as r:
                ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
                if r.status_code in (301, 302, 303, 307, 308):
                    return Raw(r.status_code, ctype, b"", r.headers.get("location"))
                buf = bytearray()
                async for chunk in r.aiter_bytes():
                    buf += chunk
                    if len(buf) > self.max_bytes:
                        raise Blocked("resposta grande demais")
                return Raw(r.status_code, ctype, bytes(buf))
