"""Regras do coletor (funções puras, testadas): quem pode ser acessado e como.

Só https, só domínios da lista (COLLECTOR_ALLOWED_HOSTS; vazio = nada é permitido),
nunca IP literal, nunca endereço que não seja público (anti-SSRF).
"""
from __future__ import annotations

import ipaddress
import re
from typing import Iterable, Optional, Tuple
from urllib.parse import urlsplit

MAX_URL_CHARS = 2000
_HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")

_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def _valid_host(h: str) -> bool:
    """Nome de domínio com ponto e TLD não numérico (recusa IP literal como 1.2.3.4)."""
    return bool(_HOST_RE.match(h)) and not h.rsplit(".", 1)[-1].isdigit()


class Blocked(Exception):
    """Pedido recusado por regra (mensagem curta, sem detalhes internos)."""


def ip_public(text: str) -> bool:
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return ip_public(str(ip.ipv4_mapped))
        if ip.sixtofour is not None and not ip_public(str(ip.sixtofour)):
            return False
        if ip.teredo is not None:
            return False
        if ip in _NAT64:
            return False
    elif ip in _CGNAT:
        return False
    return ip.is_global and not ip.is_multicast


def host_allowed(host: str, allowed: Iterable[str]) -> bool:
    """Domínio exato ou curinga de um nível (`*.exemplo.com`)."""
    for a in allowed:
        if a.startswith("*."):
            suf = a[1:]  # ".exemplo.com"
            if host.endswith(suf) and "." not in host[: -len(suf)] and host[: -len(suf)]:
                return True
        elif host == a:
            return True
    return False


def parse_url(url: str, allowed: Iterable[str]) -> Tuple[str, str]:
    """Valida a URL e devolve (host, caminho+query). Levanta Blocked."""
    if len(url) > MAX_URL_CHARS:
        raise Blocked("url longa demais")
    try:
        p = urlsplit(url.strip())
        port = p.port
    except ValueError:
        raise Blocked("url inválida")
    if p.scheme != "https":
        raise Blocked("só https")
    if p.username or p.password:
        raise Blocked("credenciais na url")
    if port not in (None, 443):
        raise Blocked("porta não permitida")
    host = (p.hostname or "").lower()
    if not _valid_host(host):  # recusa IP literal e nomes sem ponto
        raise Blocked("domínio inválido")
    if not host_allowed(host, allowed):
        raise Blocked("domínio fora da lista")
    path = p.path or "/"
    if p.query:
        path += "?" + p.query
    return host, path


def parse_allowed(env: Optional[str]) -> list:
    """`a.com, *.b.com` -> lista normalizada. Entradas inválidas são ignoradas."""
    out = []
    for raw in (env or "").split(","):
        h = raw.strip().lower()
        base = h[2:] if h.startswith("*.") else h
        if h and _valid_host(base):
            out.append(h)
    return out
