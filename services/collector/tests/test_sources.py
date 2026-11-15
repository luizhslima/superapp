import json

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.collector import Collector, Settings
from app.fetch import Raw
from app.inbox import Inbox
from app.policy import Blocked
from app.sources import hn_url, parse_feed, parse_hn

HN = json.dumps(
    {
        "hits": [
            {"objectID": "101", "title": "Ask HN: fechar o mês", "story_text": "<p>leva 3 dias. fale a@b.com</p>",
             "created_at": "2026-11-10T12:00:00Z"},
            {"objectID": "102", "comment_text": "usamos planilhas &amp; <b>conferência</b>", "story_title": "Contabilidade",
             "created_at": "2026-11-11T08:00:00Z"},
            {"objectID": "nao-numerico", "title": "x"},
            {"objectID": "103"},  # sem título nem texto
            "lixo",
        ]
    }
).encode()

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Fechamento financeiro demora</title><link>https://blog.exemplo.org/a</link>
<description>&lt;p&gt;relato de 3 dias, ligue +55 11 91234-5678&lt;/p&gt;</description>
<pubDate>Mon, 10 Nov 2026 10:00:00 GMT</pubDate></item>
<item><title>Receita de bolo</title><link>https://blog.exemplo.org/b</link><description>cenoura</description></item>
<item><title>Link ruim</title><link>javascript:alert(1)</link><description>fechamento</description></item>
<item><title>Link http</title><link>http://blog.exemplo.org/c</link><description>fechamento</description></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Conciliacao manual</title><link rel="alternate" href="https://blog.exemplo.org/at"/>
<summary>erros na conferencia</summary><updated>2026-11-12T09:00:00Z</updated></entry></feed>"""

BOMBA = b"""<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>
<rss><channel><item><title>&lol2;</title><link>https://x.com/a</link></item></channel></rss>"""
XXE = b"""<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]>
<rss><channel><item><title>&x;</title><link>https://x.com/a</link></item></channel></rss>"""


def test_hn_url_is_https_to_allowed_host_and_encoded():
    u = hn_url("fechar o mês & mais", 500)
    assert u.startswith("https://hn.algolia.com/api/v1/search_by_date?")
    assert "hitsPerPage=30" in u and " " not in u and "&mais" not in u.split("query=")[1].split("&tags")[0]


def test_parse_hn_extracts_and_cleans():
    items = parse_hn(HN, 20)
    assert [i["url"] for i in items] == [
        "https://news.ycombinator.com/item?id=101",
        "https://news.ycombinator.com/item?id=102",
    ]
    a, b = items
    assert a["title"] == "Ask HN: fechar o mês" and "[email]" in a["text"] and a["published"] == "2026-11-10"
    assert b["title"] == "Contabilidade" and b["text"] == "usamos planilhas & conferência"
    assert all(i["trust"] == "untrusted" and i["source"] == "hn" for i in items)
    assert len(parse_hn(HN, 1)) == 1


@pytest.mark.parametrize("body", [b"nao e json", b'{"hits": 3}', b"[]"])
def test_parse_hn_rejects_bad_shapes(body):
    with pytest.raises(Blocked):
        parse_hn(body, 10)


def test_parse_rss_filters_links_and_redacts():
    items = parse_feed(RSS, 20)
    assert [i["url"] for i in items] == ["https://blog.exemplo.org/a", "https://blog.exemplo.org/b"]  # sem js: nem http:
    assert "[telefone]" in items[0]["text"] and items[0]["published"] == "2026-11-10"
    filtrados = parse_feed(RSS, 20, "fechamento")
    assert [i["url"] for i in filtrados] == ["https://blog.exemplo.org/a"]


def test_parse_atom():
    (it,) = parse_feed(ATOM, 20)
    assert it["url"] == "https://blog.exemplo.org/at" and it["published"] == "2026-11-12"


@pytest.mark.parametrize("body", [BOMBA, XXE, b"<rss><nao fechado", b""])
def test_feed_with_dtd_or_broken_xml_is_rejected(body):
    with pytest.raises(Blocked):
        parse_feed(body, 10)


# ---------- endpoint, com transporte falso


class Fake:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    async def get(self, host, path):
        self.calls.append((host, path))
        return self.pages.get((host, path.split("?")[0]), Raw(404, "text/html", b""))


@pytest.fixture
def client(tmp_path, monkeypatch):
    def make(pages, allowed):
        monkeypatch.setattr(main, "inbox", Inbox(str(tmp_path)))
        monkeypatch.setattr(main, "collector", Collector(Settings(allowed_hosts=allowed, min_delay=0), Fake(pages)))
        return TestClient(main.app)

    return make


def test_search_hn_adds_to_inbox_and_export(client):
    c = client({("hn.algolia.com", "/api/v1/search_by_date"): Raw(200, "application/json", HN)}, ["hn.algolia.com"])
    r = c.post("/v1/search", json={"source": "hn", "query": "fechar mês"})
    assert r.status_code == 200 and r.json() == {"found": 2, "added": 2}
    assert c.post("/v1/search", json={"source": "hn", "query": "fechar mês"}).json()["added"] == 0  # sem duplicar
    lines = c.get("/v1/inbox/export").text.split("\n")
    assert len(lines) == 2 and lines[0].startswith("https://news.ycombinator.com/item?id=10")
    assert " ¦ 2026-11-1" in lines[0]  # usa a data de publicação


def test_search_rss_and_rules(client):
    pages = {("blog.exemplo.org", "/feed"): Raw(200, "application/rss+xml", RSS)}
    c = client(pages, ["blog.exemplo.org"])
    r = c.post("/v1/search", json={"source": "rss", "feed_url": "https://blog.exemplo.org/feed", "query": "fechamento"})
    assert r.json() == {"found": 1, "added": 1}
    # domínio fora da lista, sem parâmetros e fonte desconhecida
    assert c.post("/v1/search", json={"source": "rss", "feed_url": "https://outro.com/feed"}).status_code == 400
    assert c.post("/v1/search", json={"source": "rss"}).status_code == 400
    assert c.post("/v1/search", json={"source": "hn", "query": " "}).status_code == 400
    assert c.post("/v1/search", json={"source": "x"}).status_code == 422
    assert c.post("/v1/search", json={"source": "hn", "query": "a", "limit": 99}).status_code == 422


def test_search_hn_needs_host_in_allowlist_and_right_type(client):
    c = client({("hn.algolia.com", "/api/v1/search_by_date"): Raw(200, "application/json", HN)}, ["exemplo.com"])
    assert c.post("/v1/search", json={"source": "hn", "query": "a"}).status_code == 400
    c = client({("hn.algolia.com", "/api/v1/search_by_date"): Raw(200, "text/html", HN)}, ["hn.algolia.com"])
    assert c.post("/v1/search", json={"source": "hn", "query": "a"}).status_code == 400
