import json
import sqlite3

import pytest
import yaml

import main
from kritis_finder import stage3_download
from kritis_finder.stage3_download import Fetched
from tests.helpers import make_config

GOOD = "https://example.org/good.html"
GOOD_PAGE = ("<html><head><title>Attack</title></head><body><article><p>"
             + "A ransomware attack hit the water utility of Springfield on Monday. " * 10
             + "</p></article></body></html>")
EMPTY_PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
             b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
             b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>endobj\n"
             b"trailer<</Root 1 0 R>>\n%%EOF\n")

FAULTS = {
    "https://unreachable.example/report.pdf": (Fetched(None, "https://unreachable.example/report.pdf"),
                                               "pending", "unreachable"),
    "https://example.org/gone.html": (Fetched(404, "https://example.org/gone.html", "text/html", b"Not found"),
                                      "failed", "not_found"),
    "https://example.org/broken.html": (Fetched(500, "https://example.org/broken.html", "text/html", b"Error"),
                                        "pending", "server_error"),
    "https://example.org/blocked.html": (Fetched(403, "https://example.org/blocked.html", "text/html", b"Forbidden"),
                                         "pending", "blocked"),
    "https://example.org/scan.pdf": (Fetched(200, "https://example.org/scan.pdf", "application/pdf", EMPTY_PDF),
                                     "failed", "empty"),
    "https://example.org/empty.html": (Fetched(200, "https://example.org/empty.html", "text/html",
                                               b"<html><head><script>start()</script></head><body><div id=app></div></body></html>"), "failed", "empty"),
}


def serve(pages):
    def fake_http_get(url, timeout, max_bytes):
        if url in pages:
            return pages[url]
        return Fetched(404, url, "text/html", b"")
    return fake_http_get


def source(number, url):
    source_type = "html"
    if url.endswith(".pdf"):
        source_type = "pdf"
    return {"id": f"s{number}", "type": source_type, "url": url, "language": "en"}


def finding_urls(data):
    urls = []
    for finding in data["findings"]:
        urls.append(finding["url"])
    return urls


def run_once(project, monkeypatch, pages):
    monkeypatch.setattr(stage3_download, "http_get", serve(pages))
    code = main.main(["--unattended"], config_dir=project / "config", project_dir=project)
    newest = sorted((project / "exports").iterdir())[-1]
    return code, json.loads((newest / "findings.json").read_text(encoding="utf-8"))


def test_fault_types_are_logged_and_the_run_continues(tmp_path, monkeypatch):
    urls = list(FAULTS) + [GOOD]
    broken_feed = "https://example.org/feed.xml"
    sources = []
    for number, url in enumerate(urls):
        sources.append(source(number, url))
    sources.append({"id": "broken_feed", "type": "feed", "url": broken_feed, "language": "en"})
    make_config(tmp_path, sources=sources)
    pages = {}
    for url, (fetched, _, _) in FAULTS.items():
        pages[url] = fetched
    pages[GOOD] = Fetched(200, GOOD, "text/html", GOOD_PAGE.encode())
    pages[broken_feed] = Fetched(200, broken_feed, "application/rss+xml", b"<html><h1>502 Bad Gateway</h1>")

    code, data = run_once(tmp_path, monkeypatch, pages)
    assert code == 0
    assert finding_urls(data) == [GOOD]

    connection = sqlite3.connect(tmp_path / "data" / "findings.db")
    log = next((tmp_path / "data" / "logs").glob("run_*.log")).read_text(encoding="utf-8")
    for url, (_, status, reason) in FAULTS.items():
        assert connection.execute("SELECT status, reason FROM documents WHERE url = ?", (url,)).fetchone() \
            == (status, reason)
        assert url in log and reason in log
    assert "01a source broken_feed: broken feed" in log


def test_changed_keywords_report_a_newly_relevant_document_once(tmp_path, monkeypatch):
    url = "https://example.org/bakery.html"
    page = ("<html><body><article><p>" + "The candle maker Lumo was hit by a ransomware attack. " * 10
            + "</p></article></body></html>").encode()
    make_config(tmp_path, sources=[source(1, url)])
    pages = {url: Fetched(200, url, "text/html", page)}

    _, first = run_once(tmp_path, monkeypatch, pages)
    assert first["findings"] == []

    keywords_file = tmp_path / "config" / "keywords.yaml"
    keywords = yaml.safe_load(keywords_file.read_text(encoding="utf-8"))
    keywords["sectors"]["food"]["en"].append("candle maker")
    keywords_file.write_text(yaml.safe_dump(keywords, allow_unicode=True), encoding="utf-8")

    _, second = run_once(tmp_path, monkeypatch, pages)
    assert finding_urls(second) == [url]
    _, third = run_once(tmp_path, monkeypatch, pages)
    assert third["findings"] == []


def test_feed_new_entry_is_downloaded_old_ones_are_not(tmp_path, monkeypatch):
    feed_url = "https://news.example.org/feed.xml"
    articles = ["https://news.example.org/a1", "https://news.example.org/a2"]

    def feed(*links):
        items = ""
        for link in links:
            items += f"<item><title>{link}</title><link>{link}</link></item>"
        return f"<rss version='2.0'><channel><title>t</title>{items}</channel></rss>".encode()

    make_config(tmp_path, sources=[{"id": "news", "type": "feed", "url": feed_url, "language": "en"}])
    pages = {}
    for url in articles:
        pages[url] = Fetched(200, url, "text/html", GOOD_PAGE.encode())
    pages[feed_url] = Fetched(200, feed_url, "application/rss+xml", feed(articles[0]))
    downloads = []

    def counting(url, timeout, max_bytes):
        downloads.append(url)
        return serve(pages)(url, timeout, max_bytes)

    monkeypatch.setattr(stage3_download, "http_get", counting)
    main.main(["--unattended"], config_dir=tmp_path / "config", project_dir=tmp_path)
    pages[feed_url] = Fetched(200, feed_url, "application/rss+xml", feed(*articles))
    downloads.clear()
    main.main(["--unattended"], config_dir=tmp_path / "config", project_dir=tmp_path)
    article_downloads = []
    for url in downloads:
        if url in articles:
            article_downloads.append(url)
    assert article_downloads == [articles[1]]


def test_reported_direct_source_keeps_its_status_when_the_new_download_is_blocked(tmp_path, monkeypatch):
    make_config(tmp_path, sources=[source(1, GOOD)])
    _, first = run_once(tmp_path, monkeypatch, {GOOD: Fetched(200, GOOD, "text/html", GOOD_PAGE.encode())})
    assert finding_urls(first) == [GOOD]
    _, second = run_once(tmp_path, monkeypatch, {GOOD: Fetched(403, GOOD, "text/html", b"Forbidden")})
    assert second["findings"] == [] and second["not_retrieved"] == []
    connection = sqlite3.connect(tmp_path / "data" / "findings.db")
    assert connection.execute("SELECT status FROM documents").fetchone()[0] == "reported"
