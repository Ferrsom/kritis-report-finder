import pytest

from kritis_finder import db, stage2_register, stage3_download, stage4_blocked
from kritis_finder.models import Candidate
from kritis_finder.stage2_register import register
from tests.fixtures.examples import EXAMPLES, GOLEM_ARTICLE
from tests.helpers import make_config, make_state, status_of

ARTICLE = GOLEM_ARTICLE.read_text(encoding="utf-8")
CONSENT = EXAMPLES["https://www.bmj.com/content/385/bmj.q1389"][2].read_text(encoding="utf-8")
URLS = ["https://www.golem.de/news/a.html", "https://www.bmj.com/b", "https://www.key.aero/c",
        "https://www.radiflow.com/report.pdf"]


class FakeFirefox:
    def __init__(self, page=CONSENT):
        self.page_source = page
        self.current_url = ""
        self.opened = []
        self.closed = False

    def get(self, url):
        self.current_url = url
        self.opened.append(url)

    def accept(self):
        self.page_source = ARTICLE

    def get_cookies(self):
        return [{"name": "consent", "value": "yes", "domain": ".radiflow.com"}]


@pytest.fixture
def blocked(tmp_path, monkeypatch):
    def make(page=CONSENT, answers=(), pdf=None):
        state = make_state(make_config(tmp_path, sources=[], attended=True))
        for url in URLS:
            register(state, Candidate(url, "source:x", "en"))
        for number in range(1, 5):
            state.connection.execute("UPDATE documents SET status = ?, reason = ?, retries = ? WHERE id = ?",
                ("pending", "consent", 1, number))
        firefox = FakeFirefox(page)

        def start_firefox(settings, project_dir):
            return firefox

        def stop_firefox(driver):
            driver.closed = True

        def download_pdf(driver, url, settings):
            return pdf
        monkeypatch.setattr(stage4_blocked.browser, "start", start_firefox)
        monkeypatch.setattr(stage4_blocked.browser, "stop", stop_firefox)
        monkeypatch.setattr(stage4_blocked, "download_pdf_with_firefox_cookies", download_pdf)
        script = list(answers)

        def typed(prompt):
            text = script.pop(0)
            if text == "accept+enter":
                firefox.accept()
                return ""
            return text
        monkeypatch.setattr(stage4_blocked, "ask", typed)
        return state, firefox
    return make


def retries(state, url):
    return state.connection.execute("SELECT retries FROM documents WHERE url = ?", (url,)).fetchone()[0]


def test_pages_that_are_not_blocked_in_firefox_are_saved_without_asking(blocked):
    state, firefox = blocked(page=ARTICLE, answers=[], pdf=b"%PDF-1.4 test")
    counts = stage4_blocked.run(state)
    assert counts["saved automatically"] == 4
    for url in URLS:
        assert status_of(state.connection, url) == ("retrieved", None)
    assert firefox.closed


def test_enter_after_accepting_cookies_saves_the_page(blocked):
    state, _ = blocked(answers=["accept+enter"], pdf=b"%PDF-1.4 test")
    counts = stage4_blocked.run(state)
    assert counts == {"saved automatically": 3, "saved": 1, "skipped": 0, "never again": 0}
    for url in URLS:
        assert status_of(state.connection, url)[0] == "retrieved"


def test_enter_while_still_blocked_asks_again(blocked):
    state, _ = blocked(answers=["", "accept+enter"], pdf=b"%PDF-1.4 test")
    stage4_blocked.run(state)
    assert status_of(state.connection, URLS[0]) == ("retrieved", None)


def test_skip_and_never_again(blocked):
    state, _ = blocked(answers=["s", "x", "s", "s"])
    counts = stage4_blocked.run(state)
    assert counts == {"saved automatically": 0, "saved": 0, "skipped": 3, "never again": 1}
    assert status_of(state.connection, URLS[0]) == ("pending", "consent") and retries(state, URLS[0]) == 2
    assert status_of(state.connection, URLS[1]) == ("failed", "no_access")


def test_never_again_is_not_downloaded_again(blocked):
    state, _ = blocked(answers=["x", "s", "s", "s"])
    stage4_blocked.run(state)
    stage2_register.run(state)
    assert status_of(state.connection, URLS[0]) == ("failed", "no_access")


def test_pdf_that_does_not_come_back_as_a_pdf_stays_pending(blocked):
    state, _ = blocked(answers=["", "s"])
    state.connection.execute("UPDATE documents SET status = 'retrieved' WHERE id < 4")
    stage4_blocked.run(state)
    assert status_of(state.connection, URLS[3]) == ("pending", "consent")


def test_no_keyboard_stops_and_keeps_the_tries_of_pages_not_shown(blocked, monkeypatch):
    state, firefox = blocked()
    def eof(prompt):
        raise EOFError
    monkeypatch.setattr(stage4_blocked, "ask", eof)
    counts = stage4_blocked.run(state)
    assert counts["skipped"] == 4 and firefox.opened == [URLS[0]]
    assert retries(state, URLS[0]) == 2 and retries(state, URLS[1]) == 1


def test_firefox_closed_after_an_error(blocked, monkeypatch):
    state, firefox = blocked()

    def broken_save(row, driver, state):
        return 1 / 0
    monkeypatch.setattr(stage4_blocked, "save_if_accessible", broken_save)
    with pytest.raises(ZeroDivisionError):
        stage4_blocked.run(state)
    assert firefox.closed


def test_blocked_pages_do_not_use_a_try_in_stage3_when_attended(tmp_path, monkeypatch):
    state = make_state(make_config(tmp_path, sources=[], attended=True))
    register(state, Candidate("https://example.org/x", "source:x", "en"))

    def forbidden(url, timeout, max_bytes):
        return stage3_download.Fetched(403, url)
    monkeypatch.setattr(stage3_download, "http_get", forbidden)
    stage3_download.run(state)
    assert retries(state, "https://example.org/x") == 0


def test_second_enter_saves_a_page_the_check_still_doubts(blocked):
    state, _ = blocked(answers=["", "", "s", "s", "s"])
    stage4_blocked.run(state)
    assert status_of(state.connection, URLS[0]) == ("retrieved", None)


def test_second_enter_never_saves_the_pdf_viewer_as_a_pdf(blocked):
    state, _ = blocked(answers=["", "", "s"])
    state.connection.execute("UPDATE documents SET status = 'rejected' WHERE id < 4")
    stage4_blocked.run(state)
    assert status_of(state.connection, URLS[3]) == ("pending", "consent")
