import pytest

from kritis_finder import stage3_download
from kritis_finder.stage3_download import Downloader, Fetched
from tests.fixtures.examples import EXAMPLES, PENDING, fake_http_get
from tests.helpers import make_config

PDF_URL = "https://www.eurocontrol.int/sites/default/files/2021-12/eurocontrol-atm-cybersecurity-report.pdf"


@pytest.fixture
def downloader(tmp_path):
    return Downloader(make_config(tmp_path, sources=[]).settings)


def status_and_reason(result):
    return (result.status, result.reason)


def answer(monkeypatch, fetched, robots=None):
    calls = []

    def fake(url, timeout, max_bytes):
        calls.append(url)
        if url.endswith("/robots.txt"):
            if robots:
                return Fetched(200, url, "text/plain", robots.encode())
            return Fetched(404, url)
        return fetched
    monkeypatch.setattr(stage3_download, "http_get", fake)
    return calls


def test_pdf_is_retrieved(monkeypatch, downloader):
    monkeypatch.setattr(stage3_download, "http_get", fake_http_get)
    result = downloader.download(PDF_URL)
    assert (result.status, result.reason, result.kind) == ("retrieved", None, "pdf")
    assert result.content.startswith(b"%PDF")


def test_web_page_is_retrieved(monkeypatch, downloader):
    monkeypatch.setattr(stage3_download, "http_get", fake_http_get)
    result = downloader.download("https://www.bbc.com/news/articles/c6eq49zyx7p4o")
    assert (result.status, result.kind) == ("retrieved", "html")


@pytest.mark.parametrize("url, reason", PENDING.items())
def test_pages_in_front_of_the_content_are_pending(monkeypatch, downloader, url, reason):
    monkeypatch.setattr(stage3_download, "http_get", fake_http_get)
    assert status_and_reason(downloader.download(url)) == ("pending", reason)


def test_cloudflare_challenge_is_captcha(monkeypatch, downloader):
    path = EXAMPLES["https://www.bmj.com/content/385/bmj.q1389"][2].with_name("296e62342658-http.html")
    answer(monkeypatch, Fetched(200, "https://example.org/a", "text/html", path.read_bytes()))
    assert status_and_reason(downloader.download("https://example.org/a")) == ("pending", "captcha")


@pytest.mark.parametrize("fetched, expected", [
    (Fetched(None, "https://example.org/a"), ("pending", "unreachable")),
    (Fetched(503, "https://example.org/a"), ("pending", "server_error")),
    (Fetched(429, "https://example.org/a"), ("pending", "blocked")),
    (Fetched(404, "https://example.org/a"), ("failed", "not_found")),
    (Fetched(410, "https://example.org/a"), ("failed", "not_found")),
    (Fetched(200, "https://example.org/a", "application/zip"), ("failed", "unsupported_type")),
    (Fetched(200, "https://example.org/a", "application/pdf", too_large=True), ("failed", "too_large")),
])
def test_status_table(monkeypatch, downloader, fetched, expected):
    answer(monkeypatch, fetched)
    assert status_and_reason(downloader.download("https://example.org/a")) == expected


def test_server_errors_are_retried(monkeypatch, downloader):
    calls = answer(monkeypatch, Fetched(500, "https://example.org/a"))
    downloader.download("https://example.org/a")
    assert calls.count("https://example.org/a") == 2


def test_robots_txt_disallow(monkeypatch, downloader):
    answer(monkeypatch, Fetched(200, "https://example.org/a", "text/html", b"<html></html>"),
           robots="User-agent: *\nDisallow: /")
    assert status_and_reason(downloader.download("https://example.org/a")) == ("failed", "robots")


def test_websites_in_parallel_each_website_in_order(tmp_path, monkeypatch):
    import threading
    import time as clock
    from kritis_finder.models import Candidate
    from kritis_finder.stage2_register import register
    from tests.helpers import make_state

    state = make_state(make_config(tmp_path, sources=[], settings={"network": {"parallel_downloads": 2}}))
    urls = []
    for site in ("a", "b"):
        for number in range(3):
            urls.append(f"https://{site}.example/{number}")
    for url in urls:
        register(state, Candidate(url, "source:x", "en"))
    busy = {}
    overlaps = []
    lock = threading.Lock()

    def slow(url, timeout, max_bytes):
        site = url.split("/")[2]
        if not url.endswith("robots.txt"):
            with lock:
                if busy.get(site):
                    overlaps.append(url)
                busy[site] = True
            clock.sleep(0.2)
            with lock:
                busy[site] = False
        return Fetched(404, url)
    monkeypatch.setattr(stage3_download, "http_get", slow)

    started = clock.time()
    counts = stage3_download.run(state)
    assert counts["failed"] == 6 and overlaps == []
    assert clock.time() - started < 6 * 0.2


def test_article_about_captchas_is_not_a_captcha_page():
    from kritis_finder.stage3_download import blocked_reason
    article = ("<html><body><article><h1>Microsoft Entra ID gets MFA anti-bot checks</h1><p>"
               + "Microsoft adds a CAPTCHA challenge to block automated fraud and access denied errors. " * 40
               + "</p></article></body></html>")
    assert blocked_reason(article) is None
    short = "<html><body><article><p>Please solve the CAPTCHA to continue.</p></article></body></html>"
    assert blocked_reason(short) == "captcha"
