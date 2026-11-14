"""Extração de texto de HTML e mascaramento de dados pessoais óbvios (LGPD)."""
from __future__ import annotations

import hashlib
import re
from typing import Tuple

from bs4 import BeautifulSoup

MAX_TEXT_CHARS = 20_000
ALLOWED_TYPES = ("text/html", "application/xhtml+xml", "text/plain")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\w)\+?\d[\d\s().-]{8,}\d(?!\w)")
_DROP = ("script", "style", "noscript", "nav", "footer", "header", "form", "iframe", "svg")


def redact(text: str) -> Tuple[str, int]:
    """Troca e-mails e telefones por marcadores. O coletor não guarda contato de pessoas."""
    text, n1 = _EMAIL.subn("[email]", text)
    text, n2 = _PHONE.subn("[telefone]", text)
    return text, n1 + n2


def extract(body: bytes, content_type: str) -> Tuple[str, str, int]:
    """Devolve (título, texto, quantidade de itens mascarados). Nunca executa nada do conteúdo."""
    raw = body.decode("utf-8", errors="replace")
    title = ""
    if content_type.startswith("text/plain"):
        text = raw
    else:
        soup = BeautifulSoup(raw, "html.parser")
        title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
        for tag in soup(_DROP):
            tag.decompose()
        text = soup.get_text(" ")
    text = re.sub(r"\s+", " ", text).strip()[:MAX_TEXT_CHARS]
    text, n = redact(text)
    title, n2 = redact(title[:200])
    return title, text, n + n2


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
