import json

import pytest

from app.collector import Collector, Settings
from app.extract import extract, redact
from app.fetch import Raw
from app.inbox import Inbox
from app.policy import Blocked, host_allowed, ip_public, parse_allowed, parse_url

ALLOWED = ["exemplo.com", "*.forum.org"]


# ---------- política

@pytest.mark.parametrize(
    "ip,ok",
    [
        ("8.8.8.8", True),
        ("2606:4700:4700::1111", True),
        ("127.0.0.1", False),
        ("10.0.0.5", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("::1", False),
        ("fc00::1", False),
        ("::ffff:127.0.0.1", False),
        ("64:ff9b::7f00:1", False),
        ("2002:7f00:1::", False),
        ("lixo", False),
    ],
)
def test_ip_public(ip, ok):
    assert ip_public(ip) is ok


def test_host_allowed_exact_and_one_level_wildcard():
    assert host_allowed("exemplo.com", ALLOWED)
    assert host_allowed("a.forum.org", ALLOWED)
    assert not host_allowed("a.b.forum.org", ALLOWED)
    assert not host_allowed("forum.org", ALLOWED)
    assert not host_allowed("evilexemplo.com", ALLOWED)
    assert not host_allowed("exemplo.com.evil.io", ALLOWED)


@pytest.mark.parametrize(
    "url",
    [
        "http://exemplo.com/",
        "https://user:pw@exemplo.com/",
        "https://exemplo.com:8443/",
        "https://127.0.0.1/",
        "https://[::1]/",
        "https://localhost/",
        "https://outro.com/",
        "ftp://exemplo.com/",
        "https://exemplo.com/" + "a" * 3000,
    ],
)
def test_parse_url_blocks(url):
    with pytest.raises(Blocked):
        parse_url(url, ALLOWED)


def test_parse_url_ok_and_empty_allowlist_denies_all():
    assert parse_url("https://Exemplo.com/a?b=1", ALLOWED) == ("exemplo.com", "/a?b=1")
    with pytest.raises(Blocked):
        parse_url("https://exemplo.com/", [])
    assert parse_allowed("a.com, *.b.com, 1.2.3.4, lixo") == ["a.com", "*.b.com"]


# ---------- extração

def test_extract_drops_scripts_and_redacts_contacts():
    html = (
        b"<html><head><title>Fechar o mes</title></head><body><nav>menu</nav>"
        b"<script>alert(1)</script><p>Fale com ana@x.com ou +55 11 91234-5678.</p></body></html>"
    )
    title, text, n = extract(html, "text/html")
    assert title == "Fechar o mes"
    assert "alert" not in text and "menu" not in text
    assert "[email]" in text and "[telefone]" in text and n == 2


def test_redact_counts():
    assert redact("a@b.co e c@d.co")[1] == 2


# ---------- coleta com transporte falso


class Fake:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    async def get(self, host, path):
        self.calls.append((host, path))
        r = self.pages.get((host, path))
        if r is None:
            return Raw(404, "text/html", b"")
        return r


def collector(pages, allowed=None):
    return Collector(Settings(allowed_hosts=allowed or ALLOWED, min_delay=0), Fake(pages))


HTML = Raw(200, "text/html", b"<title>t</title><p>problema real</p>")


async def test_collects_when_robots_missing():
    c = collector({("exemplo.com", "/p"): HTML})
    it = await c.collect_one("https://exemplo.com/p")
    assert it["status"] == "ok" and it["trust"] == "untrusted" and "problema real" in it["text"]


async def test_respects_robots_disallow():
    robots = Raw(200, "text/plain", b"User-agent: *\nDisallow: /privado")
    c = collector({("exemplo.com", "/robots.txt"): robots, ("exemplo.com", "/privado/x"): HTML})
    it = await c.collect_one("https://exemplo.com/privado/x")
    assert it["status"] == "blocked" and "robots" in it["reason"]
    assert ("exemplo.com", "/privado/x") not in c.fetcher.calls  # nem chegou a pedir


async def test_robots_server_error_blocks():
    c = collector({("exemplo.com", "/robots.txt"): Raw(503, "text/plain", b""), ("exemplo.com", "/p"): HTML})
    assert (await c.collect_one("https://exemplo.com/p"))["status"] == "blocked"


async def test_redirect_to_other_domain_is_blocked():
    pages = {("exemplo.com", "/a"): Raw(302, "", b"", "https://evil.io/x")}
    it = await collector(pages).collect_one("https://exemplo.com/a")
    assert it["status"] == "blocked" and "fora da lista" in it["reason"]


async def test_redirect_within_allowlist_and_loop_limit():
    ok = {
        ("exemplo.com", "/a"): Raw(301, "", b"", "/b"),
        ("exemplo.com", "/b"): HTML,
    }
    assert (await collector(ok).collect_one("https://exemplo.com/a"))["status"] == "ok"
    loop = {("exemplo.com", "/a"): Raw(302, "", b"", "/a")}
    it = await collector(loop).collect_one("https://exemplo.com/a")
    assert it["status"] == "blocked" and "redirecionamentos" in it["reason"]


async def test_rejects_binary_and_non_200():
    pages = {
        ("exemplo.com", "/img"): Raw(200, "image/png", b"\x89PNG"),
        ("exemplo.com", "/err"): Raw(500, "text/html", b""),
    }
    c = collector(pages)
    assert (await c.collect_one("https://exemplo.com/img"))["status"] == "blocked"
    assert (await c.collect_one("https://exemplo.com/err"))["status"] == "blocked"


# ---------- exportação para o app


def test_export_text_format_limits_and_sanitizing(tmp_path):
    box = Inbox(str(tmp_path))
    box.add(
        [
            {"status": "ok", "sha256": "a", "url": "https://x.com/a", "fetched_at": "2026-11-14T10:00:00+00:00",
             "title": "Tí¦tulo\nquebrado", "text": "corpo " * 100},
            {"status": "ok", "sha256": "b", "url": "https://x.com/b c", "fetched_at": "2026-11-14T10:00:00+00:00",
             "title": "url com espaço", "text": "x"},
            {"status": "ok", "sha256": "c", "url": "https://x.com/c", "fetched_at": "2026-11-15T10:00:00+00:00",
             "title": "novo", "text": "t"},
        ]
    )
    out = box.export_text()
    lines = out.split("\n")
    assert len(lines) == 2  # a URL com espaço fica de fora
    assert lines[0] == "https://x.com/c ¦ 2026-11-15 ¦ novo ¦ t"  # mais novo primeiro
    a = lines[1].split(" ¦ ")
    assert len(a) == 4 and a[2] == "Tí tulo quebrado" and len(a[3]) <= 200
    assert len(box.export_text(limit=1).split("\n")) == 1


def test_export_respects_char_budget(tmp_path):
    box = Inbox(str(tmp_path))
    box.add([{"status": "ok", "sha256": str(n), "url": f"https://x.com/{n}",
              "fetched_at": "2026-11-14T10:00:00+00:00", "title": "t" * 100, "text": "y" * 200}
             for n in range(40)])
    out = box.export_text(limit=30)
    assert len(out) <= 3900 and len(out.split("\n")) < 30


# ---------- inbox


def test_inbox_dedups_and_skips_failures(tmp_path):
    box = Inbox(str(tmp_path))
    ok = {"status": "ok", "sha256": "h1", "url": "u1"}
    assert box.add([ok, {"status": "blocked", "sha256": ""}]) == 1
    assert box.add([ok, {"status": "ok", "sha256": "h2", "url": "u2"}]) == 1
    doc = json.loads((tmp_path / "inbox.json").read_text(encoding="utf-8"))
    assert doc["version"] == 1 and len(doc["items"]) == 2
