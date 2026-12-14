import html
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import date
from urllib.parse import quote_plus, urljoin, urlsplit

import requests

from kritis_finder import browser, stage8_summary
from kritis_finder.models import Candidate, Query
from kritis_finder.stage3_download import USER_AGENT, contains_any

log = logging.getLogger("kritis_finder")

GOOGLE = "https://www.google.com"
PERSON_ROUNDS = 3
RETRY_AFTER_SECONDS = 60
RETRY_GAP_SECONDS = 2
FINAL_RETRY_ROUNDS = 5
WAIT_FOR_PERSON_SECONDS = 15 * 60
NO_RESULTS_TEXTS = ["did not match any documents", "keine übereinstimmenden dokumente", "no results found for"]
CAPTCHA_TEXTS = ["unusual traffic", "ungewöhnlichen datenverkehr", "recaptcha", "not a robot", "kein roboter"]
REDIRECT_CODES = (301, 302, 303, 307, 308)


@dataclass
class SearchResult:
    link: str
    title: str
    snippet: str


def all_terms(keywords, section, language):
    terms = []
    for group in keywords[section].values():
        for term in group[language]:
            terms.append(term)
    return terms


def spread_order(count):
    step = 1
    while step < count:
        step = step * 2
    order = []
    taken = [False] * count
    while step >= 1:
        for position in range(0, count, step):
            if not taken[position]:
                taken[position] = True
                order.append(position)
        step = step // 2
    return order


def spread_evenly(items):
    spread = []
    for position in spread_order(len(items)):
        spread.append(items[position])
    return spread


def generated_queries(keywords, languages):
    pairs = []
    for language in languages:
        for sector in all_terms(keywords, "sectors", language):
            for incident in all_terms(keywords, "incidents", language):
                pairs.append(Query(text=str(sector) + " " + str(incident), language=language, part="generated"))
    queries = []
    for pair in spread_evenly(pairs):
        queries.append(pair)
        queries.append(Query(text=pair.text + " filetype:pdf", language=pair.language, part="generated"))
    return queries


def query_list(config):
    mode = config.settings.mode
    queries = []
    if mode == "curated" or mode == "both":
        queries.extend(spread_evenly(config.queries))
    if mode == "generated" or mode == "both":
        queries.extend(generated_queries(config.keywords, config.settings.languages))
    unique = []
    seen = set()
    for query in queries:
        key = (query.language, query.text.lower())
        if key not in seen:
            seen.add(key)
            unique.append(query)
    return unique


def queries_for_this_run(state):
    connection = state.connection
    queries = query_list(state.config)
    position_in_list = {}
    for number, query in enumerate(queries):
        connection.execute("INSERT OR IGNORE INTO search_queries (text, language, part, status) "
                           "VALUES (?, ?, ?, 'new')", (query.text, query.language, query.part))
        position_in_list[(query.text, query.language)] = number
    connection.commit()

    waiting = []
    rows = connection.execute("SELECT id, text, language, part, status, last_run_id FROM search_queries")
    for row in rows:
        key = (row["text"], row["language"])
        if key not in position_in_list:
            continue
        pending_first = 1
        if state.config.attended and row["status"] == "pending":
            pending_first = 0
        last_run = row["last_run_id"]
        if last_run is None:
            last_run = 0
        waiting.append((pending_first, last_run, position_in_list[key], row))
    waiting.sort()

    chosen = []
    for pending_first, last_run, position, row in waiting:
        chosen.append(row)
    limit = state.config.settings.max_queries_per_run
    if limit is not None:
        chosen = chosen[:limit]
    return chosen


def page_url(query_text, language, page_number, settings):
    url = (GOOGLE + "/search?q=" + quote_plus(query_text) + "&hl=" + language + "&lr=lang_" + language
           + "&start=" + str((page_number - 1) * 10))
    if settings.published_from is not None or settings.published_until is not None:
        start = settings.published_from
        if start is None:
            start = date(1990, 1, 1)
        end = settings.published_until
        if end is None:
            end = date.today()
        url += (f"&tbs=cdr:1,cd_min:{start.month}/{start.day}/{start.year}"
                f",cd_max:{end.month}/{end.day}/{end.year}")
    return url


def page_kind(url, page_source):
    if "consent.google." in url:
        return "consent"
    if "/sorry/" in url:
        return "captcha"
    text = page_source.lower()
    if 'id="rso"' in text or contains_any(text, NO_RESULTS_TEXTS):
        return "results"
    if contains_any(text, CAPTCHA_TEXTS):
        return "captcha"
    return "unknown"


def plain_text(html_part):
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", html_part, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def result_links(page_source):
    start = page_source.find('id="rso"')
    if start < 0:
        return []
    body = page_source[start:]
    titles = list(re.finditer(r'<a\b[^>]*\bhref="([^"]+)"[^>]*>\s*<h3\b[^>]*>(.*?)</h3>', body, re.S))
    results = []
    seen_links = set()
    for number, title in enumerate(titles):
        link = urljoin(GOOGLE, html.unescape(title.group(1)))
        if link in seen_links:
            continue
        seen_links.add(link)
        end = len(body)
        if number + 1 < len(titles):
            end = titles[number + 1].start()
        snippet = ""
        snippet_match = re.search(r'class="VwiC3b[^"]*"[^>]*>(.*?)</div>', body[title.end():end], re.S)
        if snippet_match is not None:
            snippet = plain_text(snippet_match.group(1))
        results.append(SearchResult(link, plain_text(title.group(2)), snippet))
    return results


def has_next_page(page_source):
    return 'id="pnnext"' in page_source


def is_google(url):
    host = urlsplit(url).netloc.lower()
    return host == "google.com" or host.endswith(".google.com") or ".google." in host


def resolve_goto(link):
    if not is_google(link):
        return link
    try:
        response = requests.get(link, allow_redirects=False, timeout=15, headers={"User-Agent": USER_AGENT})
    except requests.RequestException:
        return None
    address = response.headers.get("Location")
    if response.status_code in REDIRECT_CODES and address and not is_google(address):
        return address
    return None


@dataclass
class WaitingLink:
    result: SearchResult
    query: object
    next_try: float
    tries: int = 0


class LinkResolver:
    def __init__(self, clock=time.time, sleep=time.sleep):
        self.waiting = []
        self.candidates = []
        self.clock = clock
        self.sleep = sleep
        self.lock = threading.Lock()
        self.stop_requested = False
        self.worker = None

    def start(self):
        self.worker = threading.Thread(target=self.work, daemon=True)
        self.worker.start()

    def work(self):
        while not self.stop_requested:
            self.resolve_due(from_worker=True)
            time.sleep(1)

    def add(self, result, query):
        with self.lock:
            self.waiting.append(WaitingLink(result, query, next_try=self.clock()))

    def make_candidate(self, address, link, unresolved=False):
        return Candidate(url=address, origin="query:" + link.query["text"], language=link.query["language"],
                         title=link.result.title, excerpt=link.result.snippet, unresolved=unresolved)

    def due_links(self):
        due = []
        with self.lock:
            for link in self.waiting:
                if self.clock() >= link.next_try:
                    due.append(link)
        return due

    def resolve_due(self, from_worker=False):
        for link in self.due_links():
            if from_worker and self.stop_requested:
                return
            if link.tries > 0:
                self.sleep(RETRY_GAP_SECONDS)
            address = resolve_goto(link.result.link)
            with self.lock:
                if address is not None:
                    self.waiting.remove(link)
                    self.candidates.append(self.make_candidate(address, link))
                else:
                    link.tries += 1
                    link.next_try = self.clock() + RETRY_AFTER_SECONDS

    def finish(self):
        if self.worker is not None:
            self.stop_requested = True
            self.worker.join()
        self.resolve_due()
        for round_number in range(FINAL_RETRY_ROUNDS):
            if not self.waiting:
                break
            earliest = self.waiting[0].next_try
            for link in self.waiting:
                if link.next_try < earliest:
                    earliest = link.next_try
            seconds = 0
            if earliest > self.clock():
                seconds = int(earliest - self.clock())
            print("      waiting for Google: " + str(len(self.waiting)) + " links left, next try in "
                  + str(seconds) + " s (round " + str(round_number + 1) + " of " + str(FINAL_RETRY_ROUNDS) + ")",
                  flush=True)
            if earliest > self.clock():
                self.sleep(earliest - self.clock())
            before = len(self.waiting)
            self.resolve_due()
            log.info("01b resolving links: %d of %d held-back links came through",
                     before - len(self.waiting), before)
        for link in self.waiting:
            self.candidates.append(self.make_candidate(link.result.link, link, unresolved=True))
        unresolved = len(self.waiting)
        self.waiting = []
        return unresolved


def wait_for_person(driver, kind):
    if kind == "unknown":
        print("\n  Google shows an unexpected page. Please handle it in the Firefox window; the search waits.")
    else:
        print("\n  Google shows a " + kind + " page. Please handle it in the Firefox window; the search waits.")
    browser.alert(driver)
    started = time.time()
    while time.time() - started < WAIT_FOR_PERSON_SECONDS:
        time.sleep(2)
        if page_kind(driver.current_url, driver.page_source) == "results":
            return True
    return False


def open_result_page(driver, url, attended):
    driver.get(url)
    kind = page_kind(driver.current_url, driver.page_source)
    rounds = 0
    while kind != "results":
        if not attended:
            return kind
        if rounds == PERSON_ROUNDS:
            return kind
        if not wait_for_person(driver, kind):
            return kind
        rounds += 1
        driver.get(url)
        kind = page_kind(driver.current_url, driver.page_source)
    return None


def run_query(driver, query, state, resolver):
    settings = state.config.settings
    pages_read = 0
    links_found = 0
    for page_number in range(1, settings.result_pages_per_query + 1):
        url = page_url(query["text"], query["language"], page_number, settings)
        problem = open_result_page(driver, url, state.config.attended)
        if problem is not None:
            return pages_read, links_found, problem
        page_source = driver.page_source
        results = result_links(page_source)
        if not results and 'id="rso"' in page_source and "<h3" in page_source:
            log.warning("01b query '%s' page %d: Google shows results but no links were read; "
                        "Google's page format may have changed", query["text"], page_number)
        for result in results:
            resolver.add(result, query)
        pages_read += 1
        links_found += len(results)
        if not has_next_page(page_source):
            break
        if page_number < settings.result_pages_per_query:
            time.sleep(settings.pause_between_pages_seconds)
    return pages_read, links_found, None


def save_query_status(state, query, problem):
    status = "done"
    if problem is not None:
        status = "pending"
    state.connection.execute("UPDATE search_queries SET status = ?, last_run_id = ? WHERE id = ?",
                             (status, state.run_id, query["id"]))
    state.connection.commit()


def log_query_list(queries):
    lines = []
    for query in queries:
        lines.append("  [" + query["language"] + "] " + query["text"])
    log.info("01b search: %d queries this run:\n%s", len(queries), "\n".join(lines))


def run(state):
    queries = queries_for_this_run(state)
    counts = {"queries": len(queries), "pending": 0, "pages": 0, "links": 0, "unresolved": 0}
    if not queries:
        return counts
    log_query_list(queries)
    print("      " + str(len(queries)) + " queries (full list in the log)")

    driver = browser.start(state.config.settings, state.config.project_dir)
    resolver = LinkResolver()
    resolver.start()
    try:
        for number, query in enumerate(queries, start=1):
            stage8_summary.progress(number - 1, len(queries), "queries done")
            try:
                pages, links, problem = run_query(driver, query, state, resolver)
            except Exception as error:
                pages = 0
                links = 0
                problem = "error (" + error.__class__.__name__ + ")"
            save_query_status(state, query, problem)
            counts["pages"] += pages
            counts["links"] += links
            if problem is not None:
                counts["pending"] += 1
                log.warning("01b query '%s': %s, saved as pending", query["text"], problem)
            else:
                log.info("01b query '%s': %d pages, %d links", query["text"], pages, links)
            if number < len(queries):
                time.sleep(state.config.settings.pause_between_queries_seconds)
        stage8_summary.progress(len(queries), len(queries), "queries done")
    finally:
        browser.stop(driver)
    counts["unresolved"] = resolver.finish()
    state.candidates.extend(resolver.candidates)
    return counts
