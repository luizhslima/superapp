"""Fontes oficiais estruturadas: busca do Hacker News (API pública) e feeds RSS/Atom.

Preferíveis a raspar HTML: o formato é feito para ser lido por programas. Tudo que vem de fora
é dado não confiável: vira texto simples, mascarado e curto. Feeds com DTD são recusados
(`defusedxml`): entidades externas e "bombas de entidades" não passam.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Dict, List, Optional
from urllib.parse import urlencode
from xml.etree.ElementTree import Element, ParseError

from defusedxml import ElementTree as DET
from defusedxml.common import DefusedXmlException

from .extract import digest, extract
from .policy import Blocked

MAX_ITEMS = 30
HN_HOST = "hn.algolia.com"
JSON_TYPES = ("application/json",)
XML_TYPES = ("application/rss+xml", "application/atom+xml", "application/xml", "text/xml")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def hn_url(query: str, limit: int) -> str:
    q = urlencode(
        {"query": query, "tags": "(story,comment)", "hitsPerPage": max(1, min(limit, MAX_ITEMS))}
    )
    return f"https://{HN_HOST}/api/v1/search_by_date?{q}"


def _plain(html: str, max_chars: int) -> tuple:
    _, text, n = extract(html.encode("utf-8", errors="replace"), "text/html")
    return text[:max_chars], n


def _item(source: str, url: str, title_html: str, body_html: str, published: str) -> Optional[dict]:
    if not url.startswith("https://") or len(url) > 300 or any(c.isspace() for c in url):
        return None
    title, n1 = _plain(title_html, 200)
    text, n2 = _plain(body_html, 20_000)
    if not title and not text:
        return None
    return {
        "url": url,
        "status": "ok",
        "reason": "",
        "title": title,
        "text": text,
        "sha256": digest(url + "\n" + text),
        "redacted": n1 + n2,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "published": published,
        "trust": "untrusted",
        "source": source,
    }


def parse_hn(body: bytes, limit: int) -> List[dict]:
    try:
        data = json.loads(body.decode("utf-8", errors="replace"))
    except ValueError:
        raise Blocked("json inválido")
    hits = data.get("hits") if isinstance(data, dict) else None
    if not isinstance(hits, list):
        raise Blocked("resposta inesperada")
    out: List[dict] = []
    for h in hits:
        if not isinstance(h, dict):
            continue
        oid = str(h.get("objectID", ""))
        if not oid.isdigit():
            continue
        title = str(h.get("title") or h.get("story_title") or "")
        text = str(h.get("comment_text") or h.get("story_text") or "")
        published = str(h.get("created_at") or "")[:10]
        it = _item(
            "hn",
            f"https://news.ycombinator.com/item?id={oid}",
            title,
            text,
            published if _DATE.match(published) else "",
        )
        if it:
            out.append(it)
        if len(out) >= min(limit, MAX_ITEMS):
            break
    return out


def _local(tag: object) -> str:
    return tag.split("}")[-1].lower() if isinstance(tag, str) else ""


def _date(value: str) -> str:
    value = (value or "").strip()
    if _DATE.match(value):
        return value[:10]
    try:
        return parsedate_to_datetime(value).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return ""


def _link(entry: Element) -> str:
    for c in entry:
        if _local(c.tag) == "link":
            href = c.get("href")
            if href and c.get("rel") in (None, "alternate"):
                return href.strip()
            if (c.text or "").strip():
                return c.text.strip()
    return ""


def parse_feed(body: bytes, limit: int, query: str = "") -> List[dict]:
    try:
        root = DET.fromstring(body, forbid_dtd=True)
    except (DefusedXmlException, ParseError):
        raise Blocked("feed inválido")
    words = query.lower().split()
    out: List[dict] = []
    for entry in root.iter():
        if _local(entry.tag) not in ("item", "entry"):
            continue
        f: Dict[str, str] = {}
        for c in entry:
            name = _local(c.tag)
            if name not in f and name != "link":
                f[name] = (c.text or "").strip()
        title = f.get("title", "")
        text = f.get("description") or f.get("summary") or f.get("content") or f.get("encoded") or ""
        if words and not any(w in (title + " " + text).lower() for w in words):
            continue
        it = _item(
            "rss",
            _link(entry),
            title,
            text,
            _date(f.get("pubdate") or f.get("updated") or f.get("published") or ""),
        )
        if it:
            out.append(it)
        if len(out) >= min(limit, MAX_ITEMS):
            break
    return out
