import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib import robotparser
from urllib.parse import urlsplit

import requests
import trafilatura

from kritis_finder import db, stage8_summary
from kritis_finder.stage2_register import BLOCKED_REASONS

log = logging.getLogger("kritis_finder")

USER_AGENT = "Mozilla/5.0 (compatible; KRITIS-Report-Finder/1.0)"

BLOCK_PHRASES = {
    "captcha": ["are you a robot", "verify you are human", "just a moment",
                "enable javascript and cookies to continue", "establishing a secure connection",
                "checking your browser"],
    "consent": ["consenting to the use of", "consent to the use of", "we process your data",
                "zustimmen und weiter", "akzeptieren und weiter"],
    "paywall": ["premium member to read", "subscribe to continue", "subscribe to read"],
    "blocked": ["you have been blocked", "respect our robot policy"],
}
BLOCK_WORDS = {
    "captcha": ["captcha", "not a robot", "kein roboter", "unusual traffic"],
    "consent": ["accept cookies", "einwilligung", "cookie consent"],
    "paywall": ["this is a premium", "subscribers only", "for subscribers", "nur für abonnenten",
                "jetzt abonnieren", "abo abschließen", "plus-artikel"],
    "blocked": ["access denied", "zugriff verweigert"],
}
CHECKED_CHARACTERS = 1500
SHORT_PAGE = 2000
CONSENT_URL_WORDS = ["consent", "zustimmung", "einwilligung", "cookie-auswahl"]
WANTED_CONTENT_TYPES = ["pdf", "html", "xml", "text/", "octet-stream"]


@dataclass
class Fetched:
    status: int | None
    url: str
    content_type: str = ""
    content: bytes = b""
    too_large: bool = False


@dataclass
class DownloadResult:
    status: str
    reason: str | None = None
    kind: str | None = None
    content: bytes = b""


def contains_any(text, words):
    for word in words:
        if word in text:
            return True
    return False


def http_get(url, timeout, max_bytes):
    try:
        with requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout,
                          stream=True, allow_redirects=True) as response:
            content_type = response.headers.get("Content-Type", "").lower()
            fetched = Fetched(response.status_code, response.url, content_type)
            length = response.headers.get("Content-Length")
            if length and length.isdigit() and int(length) > max_bytes:
                fetched.too_large = True
                return fetched
            if content_type and not contains_any(content_type, WANTED_CONTENT_TYPES):
                return fetched
            body = bytearray()
            for chunk in response.iter_content(65536):
                body.extend(chunk)
                if len(body) > max_bytes:
                    fetched.too_large = True
                    return fetched
            fetched.content = bytes(body)
            return fetched
    except requests.RequestException as error:
        log.info("03 download %s: %s", url, error.__class__.__name__)
        return Fetched(None, url)


def file_kind(content_type, content):
    if content.startswith(b"%PDF") or "pdf" in content_type:
        return "pdf"
    start = content.lstrip()[:15].lower()
    if "html" in content_type or start.startswith(b"<!doctype html") or start.startswith(b"<html"):
        return "html"
    return None


def blocked_reason(html, final_url=""):
    if contains_any(final_url.lower(), CONSENT_URL_WORDS):
        return "consent"
    page_text = trafilatura.extract(html)
    if page_text is None:
        page_text = ""
    start = page_text[:CHECKED_CHARACTERS].lower()
    for reason, phrases in BLOCK_PHRASES.items():
        if contains_any(start, phrases):
            return reason
    if len(page_text) < SHORT_PAGE:
        for reason, words in BLOCK_WORDS.items():
            if contains_any(start, words):
                return reason
    return None


class Downloader:
    def __init__(self, settings):
        self.settings = settings
        self.robots_rules = {}
        self.last_request = {}

    def wait_for_website(self, website):
        seconds_since_last = time.time() - self.last_request.get(website, 0)
        if seconds_since_last < self.settings.pause_per_host_seconds:
            time.sleep(self.settings.pause_per_host_seconds - seconds_since_last)
        self.last_request[website] = time.time()

    def get(self, url, max_bytes):
        website = urlsplit(url).netloc
        for attempt in range(self.settings.retries + 1):
            self.wait_for_website(website)
            fetched = http_get(url, self.settings.timeout_seconds, max_bytes)
            if fetched.status is not None and fetched.status < 500:
                return fetched
        return fetched

    def allowed_by_robots(self, url):
        parts = urlsplit(url)
        website = parts.netloc
        if website not in self.robots_rules:
            rules = robotparser.RobotFileParser()
            fetched = self.get(parts.scheme + "://" + website + "/robots.txt", 1_000_000)
            if fetched.status == 200 and fetched.content:
                rules.parse(fetched.content.decode("utf-8", errors="replace").splitlines())
            else:
                rules.allow_all = True
            self.robots_rules[website] = rules
        return self.robots_rules[website].can_fetch(USER_AGENT, url)

    def download(self, url):
        if not self.allowed_by_robots(url):
            return DownloadResult("failed", "robots")
        max_bytes = int(self.settings.max_file_size_mb * 1024 * 1024)
        fetched = self.get(url, max_bytes)
        if fetched.status is None:
            return DownloadResult("pending", "unreachable")
        if fetched.status >= 500:
            return DownloadResult("pending", "server_error")
        if fetched.status == 404 or fetched.status == 410:
            return DownloadResult("failed", "not_found")
        if fetched.status >= 400:
            return DownloadResult("pending", "blocked")
        if fetched.too_large:
            return DownloadResult("failed", "too_large")
        kind = file_kind(fetched.content_type, fetched.content)
        if kind is None:
            return DownloadResult("failed", "unsupported_type")
        if kind == "pdf" and not fetched.content.startswith(b"%PDF"):
            return DownloadResult("failed", "unsupported_type")
        if kind == "html":
            reason = blocked_reason(fetched.content, fetched.url)
            if reason is not None:
                return DownloadResult("pending", reason)
        return DownloadResult("retrieved", None, kind, fetched.content)


def group_by_website(documents):
    groups = {}
    for row in documents:
        website = urlsplit(row["url"]).netloc
        if website not in groups:
            groups[website] = []
        groups[website].append(row)
    return groups


def download_website(downloader, rows):
    results = []
    for row in rows:
        try:
            result = downloader.download(row["url"])
        except Exception as error:
            log.info("03 download %s: %s", row["url"], error.__class__.__name__)
            result = DownloadResult("pending", "unreachable")
        results.append((row, result))
    return results


def save_result(state, row, result, counts):
    if result.status != "retrieved" and row["previous_status"]:
        db.restore_previous_status(state.connection, row["id"], row["previous_status"])
        counts["kept"] += 1
    elif result.status == "retrieved":
        path = state.temp_dir / (str(row["id"]) + "." + result.kind)
        path.write_bytes(result.content)
        db.mark_retrieved(state.connection, row["id"], path)
        counts["ok"] += 1
    elif result.status == "pending":
        retries = row["retries"] + 1
        if state.config.attended and result.reason in BLOCKED_REASONS:
            retries = row["retries"]
        db.mark_pending(state.connection, row["id"], result.reason, retries)
        counts["pending"] += 1
    else:
        db.mark_failed(state.connection, row["id"], result.reason, state.run_id)
        counts["failed"] += 1
    reason = ""
    if result.reason is not None:
        reason = result.reason
    log.info("03 download %s %s %s", row["url"], result.status, reason)


def run(state):
    downloader = Downloader(state.config.settings)
    state.temp_dir.mkdir(parents=True, exist_ok=True)
    counts = {"ok": 0, "pending": 0, "failed": 0, "kept": 0}
    documents = db.documents_with_status(state.connection, "new")
    groups = list(group_by_website(documents).values())

    done = 0
    with ThreadPoolExecutor(max_workers=state.config.settings.parallel_downloads) as pool:
        downloaders = [downloader] * len(groups)
        for website_results in pool.map(download_website, downloaders, groups):
            for row, result in website_results:
                save_result(state, row, result, counts)
                done += 1
                stage8_summary.progress(done, len(documents), "links")
    state.counts["downloaded"] = counts["ok"]
    return counts
