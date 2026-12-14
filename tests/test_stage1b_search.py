from datetime import date
from pathlib import Path

import pytest

from kritis_finder import stage1b_search, stage2_register
from kritis_finder.models import Candidate
from kritis_finder.stage1b_search import (LinkResolver, SearchResult, generated_queries, has_next_page, page_kind,
                                          page_url, query_list, result_links, spread_order)
from tests.helpers import make_config, make_state, status_of

PAGES = Path(__file__).resolve().parent / "fixtures" / "search_pages"
RESULTS = (PAGES / "q03-p01-results.html").read_text(encoding="utf-8")
LAST = (PAGES / "q02-p29-last.html").read_text(encoding="utf-8")
CAPTCHA = (PAGES / "q01-p01-captcha.html").read_text(encoding="utf-8")


def test_curated_list(tmp_path):
    config = make_config(tmp_path, sources=[])
    assert len(query_list(config)) == 397


def test_generated_list_is_every_sector_times_every_incident_term(tmp_path):
    config = make_config(tmp_path, sources=[])
    keywords = {"sectors": {"water": {"de": ["Wasserwerk"], "en": ["water utility", "waterworks"]}},
                "incidents": {"cyber": {"de": ["Cyberangriff"], "en": ["ransomware"]}}}
    texts = []
    for query in generated_queries(keywords, ["de", "en"]):
        texts.append((query.language, query.text))
    assert texts == [("de", "Wasserwerk Cyberangriff"), ("de", "Wasserwerk Cyberangriff filetype:pdf"),
                     ("en", "waterworks ransomware"), ("en", "waterworks ransomware filetype:pdf"),
                     ("en", "water utility ransomware"), ("en", "water utility ransomware filetype:pdf")]


def test_generated_list_in_one_language():
    keywords = {"sectors": {"water": {"de": ["Wasserwerk"], "en": ["waterworks"]}},
                "incidents": {"cyber": {"de": ["Cyberangriff"], "en": ["ransomware"]}}}
    for query in generated_queries(keywords, ["en"]):
        assert query.language == "en"


def test_spread_order():
    assert spread_order(8) == [0, 4, 2, 6, 1, 3, 5, 7]
    assert sorted(spread_order(387)) == list(range(387))


def test_first_queries_cover_both_languages_and_all_parts(tmp_path):
    config = make_config(tmp_path, sources=[])
    first_fifty = query_list(config)[:50]
    languages = set()
    parts = set()
    for query in first_fifty:
        languages.add(query.language)
        parts.add(query.part)
    assert languages == {"de", "en"}
    assert parts == {"combinations", "reports", "extra"}


def test_rotation_with_max_queries_per_run(tmp_path):
    config = make_config(tmp_path, sources=[], settings={"search": {"max_queries_per_run": 3}})
    first = make_state(config)
    taken = stage1b_search.queries_for_this_run(first)
    for row in taken:
        first.connection.execute("UPDATE search_queries SET last_run_id = ? WHERE id = ?", (first.run_id, row["id"]))
    second = make_state(config, first.connection)
    next_taken = stage1b_search.queries_for_this_run(second)
    taken_ids = []
    for row in taken:
        taken_ids.append(row["id"])
    next_taken_ids = []
    for row in next_taken:
        next_taken_ids.append(row["id"])
    assert taken_ids == [1, 2, 3] and next_taken_ids == [4, 5, 6]


def test_pending_queries_first_in_attended_runs(tmp_path):
    config = make_config(tmp_path, sources=[], attended=True, settings={"search": {"max_queries_per_run": 2}})
    state = make_state(config)
    stage1b_search.queries_for_this_run(state)
    state.connection.execute("UPDATE search_queries SET status = 'pending', last_run_id = 1 WHERE id = 50")
    assert stage1b_search.queries_for_this_run(state)[0]["id"] == 50


def test_page_url_with_language_paging_and_date_range(tmp_path):
    settings = make_config(tmp_path, sources=[], settings={"date_filter": {"published_from": "2025-01-01"}}).settings
    url = page_url("Wasserwerk Cyberangriff", "de", 3, settings)
    assert url.startswith("https://www.google.com/search?q=Wasserwerk+Cyberangriff&hl=de&lr=lang_de&start=20")
    assert f"&tbs=cdr:1,cd_min:1/1/2025,cd_max:{date.today().month}/{date.today().day}/{date.today().year}" in url


def test_saved_result_page_gives_the_normal_results():
    results = result_links(RESULTS)
    assert len(results) == 9
    with_snippet = 0
    for result in results:
        assert result.link.startswith("https://www.google.com/goto?url=")
        if result.snippet:
            with_snippet += 1
    assert results[0].title == "Cyberangriff auf Wasserwerk: Routine-Check mit Folgen"
    assert with_snippet >= 7


def test_next_page():
    assert has_next_page(RESULTS) and not has_next_page(LAST)


def test_captcha_and_consent_are_recognised():
    assert page_kind("https://www.google.com/sorry/index?continue=x", CAPTCHA) == "captcha"
    assert page_kind("https://www.google.com/search?q=x", CAPTCHA) == "captcha"
    assert page_kind("https://consent.google.com/ml?continue=x", "") == "consent"
    assert page_kind("https://www.google.com/search?q=x", RESULTS) == "results"


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def google_like(monkeypatch, clock, at_once=4):
    held_since = {}

    def fake(link):
        if not link.startswith("https://www.google.com/goto"):
            return link
        number = int(link.rsplit("=", 1)[1])
        if number % 10 < at_once:
            return f"https://site{number}.example/article"
        if link not in held_since:
            held_since[link] = clock()
        if clock() - held_since[link] >= 60:
            return f"https://site{number}.example/article"
        return None
    monkeypatch.setattr(stage1b_search, "resolve_goto", fake)


QUERY = {"text": "water utility ransomware", "language": "en"}


def test_held_back_links_are_resolved_later(monkeypatch):
    clock = Clock()
    google_like(monkeypatch, clock)
    resolver = LinkResolver(clock=clock, sleep=clock.sleep)
    for number in range(10):
        resolver.add(SearchResult(f"https://www.google.com/goto?url={number}", f"title {number}", ""), QUERY)
    resolver.resolve_due()
    assert len(resolver.candidates) == 4 and len(resolver.waiting) == 6
    clock.now += 100
    resolver.resolve_due()
    assert len(resolver.candidates) == 10 and not resolver.waiting
    assert resolver.candidates[0].origin == "query:water utility ransomware"


def test_background_worker_resolves_while_the_search_goes_on(monkeypatch):
    import time as real

    def fake_resolve(link):
        return "https://site.example/" + link[-1]
    monkeypatch.setattr(stage1b_search, "resolve_goto", fake_resolve)
    resolver = LinkResolver()
    resolver.start()
    for number in range(3):
        resolver.add(SearchResult(f"https://www.google.com/goto?url={number}", "t", ""), QUERY)
    deadline = real.time() + 5
    while len(resolver.candidates) < 3 and real.time() < deadline:
        real.sleep(0.05)
    assert resolver.finish() == 0 and len(resolver.candidates) == 3


def test_links_never_resolved_stay_pending(monkeypatch):
    clock = Clock()

    def never_resolved(link):
        return None
    monkeypatch.setattr(stage1b_search, "resolve_goto", never_resolved)
    resolver = LinkResolver(clock=clock, sleep=clock.sleep)
    resolver.add(SearchResult("https://www.google.com/goto?url=1", "Hospital hit", "snippet"), QUERY)
    assert resolver.finish() == 1
    assert resolver.candidates[0].unresolved and resolver.candidates[0].excerpt == "snippet"


def test_unresolved_link_is_listed_once_then_gives_up(tmp_path):
    config = make_config(tmp_path, sources=[])
    first = make_state(config)
    url = "https://www.google.com/goto?url=1"
    first.candidates = [Candidate(url, "query:x", "en", title="t", excerpt="s", unresolved=True)]
    stage2_register.run(first)
    assert status_of(first.connection, url) == ("pending", "unresolved")
    second = make_state(config, first.connection)
    stage2_register.run(second)
    assert status_of(first.connection, url) == ("failed", "gave_up")


class FakeFirefox:
    def __init__(self, captcha_for=()):
        self.current_url = ""
        self.page_source = ""
        self.captcha_for = captcha_for

    def get(self, url):
        self.current_url = url
        asks_for_captcha = False
        for word in self.captcha_for:
            if f"q={word}" in url:
                asks_for_captcha = True
        if asks_for_captcha:
            self.current_url = "https://www.google.com/sorry/index"
            self.page_source = CAPTCHA
        elif "start=10" in url:
            self.page_source = LAST
        else:
            self.page_source = RESULTS


@pytest.fixture
def search_state(tmp_path, monkeypatch):
    def make(captcha_for=(), attended=False):
        config = make_config(tmp_path, sources=[], attended=attended,
                             settings={"search": {"max_queries_per_run": 2, "pause_between_pages_seconds": 0.01,
                                                  "pause_between_queries_seconds": 0.01}})
        firefox = FakeFirefox(captcha_for)

        def start_firefox(settings, project_dir):
            return firefox

        def stop_firefox(driver):
            return None

        def fake_resolve(link):
            return "https://site.example/" + link[-12:]
        monkeypatch.setattr(stage1b_search.browser, "start", start_firefox)
        monkeypatch.setattr(stage1b_search.browser, "stop", stop_firefox)
        monkeypatch.setattr(stage1b_search, "resolve_goto", fake_resolve)
        return make_state(config)
    return make


def test_search_reads_pages_until_there_is_no_next_page(search_state):
    state = search_state()
    counts = stage1b_search.run(state)
    assert counts == {"queries": 2, "pending": 0, "pages": 4, "links": 38, "unresolved": 0}
    assert len(state.candidates) == 38
    assert state.candidates[0].origin == "query:critical infrastructure cyberattack"
    statuses = []
    for row in state.connection.execute("SELECT status FROM search_queries WHERE last_run_id = ?", (state.run_id,)):
        statuses.append(row[0])
    assert statuses == ["done", "done"]


def test_unattended_captcha_makes_the_query_pending(search_state):
    state = search_state(captcha_for=("critical+infrastructure+cyberattack",))
    counts = stage1b_search.run(state)
    assert counts["pending"] == 1 and counts["pages"] == 2
    row = state.connection.execute("SELECT status FROM search_queries WHERE id = 1").fetchone()
    assert row[0] == "pending"


def test_a_page_without_result_list_is_never_read_as_zero_results():
    assert page_kind("https://www.google.com/search?q=x", "<html><body>Bitte warten …</body></html>") == "unknown"
    no_matches = "<html><body>Your search - xyz - did not match any documents.</body></html>"
    assert page_kind("https://www.google.com/search?q=x", no_matches) == "results"


class SolvingFirefox(FakeFirefox):
    def __init__(self, answers):
        super().__init__()
        self.answers = list(answers)

    def get(self, url):
        self.current_url = url
        page = "results"
        if self.answers:
            page = self.answers.pop(0)
        if page == "captcha":
            self.current_url = "https://www.google.com/sorry/index"
            self.page_source = CAPTCHA
        else:
            self.page_source = LAST


def person_answers(driver, kind):
    return True


def test_wrong_captcha_answer_waits_again_then_reads_the_results(search_state, monkeypatch):
    state = search_state()
    state.config.attended = True
    monkeypatch.setattr(stage1b_search, "wait_for_person", person_answers)
    firefox = SolvingFirefox(["captcha", "captcha", "results"])
    pages, links, problem = stage1b_search.run_query(firefox, {"text": "x", "language": "de"}, state,
                                                     LinkResolver())
    assert (pages, links, problem) == (1, 10, None)


def test_captcha_that_never_goes_away_makes_the_query_pending(search_state, monkeypatch):
    state = search_state()
    state.config.attended = True
    monkeypatch.setattr(stage1b_search, "wait_for_person", person_answers)
    firefox = SolvingFirefox(["captcha"] * 10)
    assert stage1b_search.run_query(firefox, {"text": "x", "language": "de"}, state, LinkResolver())[2] == "captcha"
