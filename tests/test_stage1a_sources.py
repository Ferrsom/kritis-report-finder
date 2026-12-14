from datetime import date
from pathlib import Path

from kritis_finder import stage1a_sources, stage3_download
from kritis_finder.stage3_download import Fetched
from tests.helpers import make_config, make_state

FEEDS = Path(__file__).parent / "fixtures" / "feeds"


def feed_source(name, language="de"):
    return {"id": name, "type": "feed", "url": f"https://feeds.example/{name}.xml", "language": language}


def serve_feeds(monkeypatch, extra=None):
    def fake(url, timeout, max_bytes):
        if extra and url in extra:
            return extra[url]
        name = url.rsplit("/", 1)[-1]
        path = FEEDS / name
        if url.startswith("https://feeds.example/") and path.is_file():
            return Fetched(200, url, "application/rss+xml", path.read_bytes())
        return Fetched(None, url)
    monkeypatch.setattr(stage3_download, "http_get", fake)


def run_1a(tmp_path, monkeypatch, sources, settings=None, extra=None):
    serve_feeds(monkeypatch, extra)
    state = make_state(make_config(tmp_path, sources=sources, settings=settings))
    counts = stage1a_sources.run(state)
    return state, counts


def test_rss_feed_entries_become_candidates(tmp_path, monkeypatch):
    state, counts = run_1a(tmp_path, monkeypatch, [feed_source("rss")])
    assert counts["links"] == 3
    first = state.candidates[0]
    assert first.origin == "source:rss" and first.language == "de"
    assert first.title == "Cyberangriff auf Stadtwerke Würzburg"
    assert first.published == date(2026, 11, 30)
    assert first.excerpt == "Die Stadtwerke meldeten einen Hackerangriff auf ihre IT."


def test_atom_feed(tmp_path, monkeypatch):
    state, _ = run_1a(tmp_path, monkeypatch, [feed_source("atom", "en")])
    urls = []
    for candidate in state.candidates:
        urls.append(candidate.url)
    assert urls == ["https://news.example.org/water-utility-ransomware"]


def test_early_date_filter(tmp_path, monkeypatch):
    state, _ = run_1a(tmp_path, monkeypatch, [feed_source("rss")],
                      settings={"date_filter": {"published_from": "2025-01-01"}})
    titles = []
    for candidate in state.candidates:
        titles.append(candidate.title)
    assert titles == ["Cyberangriff auf Stadtwerke Würzburg", "Eintrag ohne Datum"]


def test_broken_feed_is_logged_and_others_continue(tmp_path, monkeypatch, caplog):
    state, counts = run_1a(tmp_path, monkeypatch, [feed_source("broken"), feed_source("atom", "en")])
    assert counts["failed"] == 1 and counts["links"] == 1
    assert "01a source broken: broken feed" in caplog.text


def test_unreachable_feed(tmp_path, monkeypatch, caplog):
    _, counts = run_1a(tmp_path, monkeypatch, [feed_source("missing")])
    assert counts["failed"] == 1
    assert "01a source missing: unreachable" in caplog.text


def test_feed_with_error_page(tmp_path, monkeypatch, caplog):
    url = "https://feeds.example/gone.xml"
    _, counts = run_1a(tmp_path, monkeypatch, [feed_source("gone")], extra={url: Fetched(404, url)})
    assert counts["failed"] == 1 and "HTTP 404" in caplog.text


def test_empty_feed_is_a_warning(tmp_path, monkeypatch, caplog):
    _, counts = run_1a(tmp_path, monkeypatch, [feed_source("empty")])
    assert counts["empty"] == 1 and counts["failed"] == 0
    assert "the feed has 0 entries" in caplog.text


def test_direct_sources(tmp_path, monkeypatch):
    state, _ = run_1a(tmp_path, monkeypatch, [{"id": "abw", "type": "pdf", "url": "https://abw.example/r.pdf",
                                               "language": "en", "name": "ABW report"}])
    candidates = []
    for candidate in state.candidates:
        candidates.append((candidate.url, candidate.origin, candidate.title))
    assert candidates == [("https://abw.example/r.pdf", "source:abw", "ABW report")]
