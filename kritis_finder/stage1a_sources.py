import html
import logging
import re
from datetime import date

import feedparser

from kritis_finder import stage8_summary
from kritis_finder.models import Candidate
from kritis_finder.stage3_download import Downloader
from kritis_finder.stage5_extract import in_date_range

log = logging.getLogger("kritis_finder")

MAX_FEED_BYTES = 20 * 1024 * 1024
EXCERPT_LENGTH = 300


def entry_date(entry):
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        value = entry.get(key)
        if value:
            return date(value.tm_year, value.tm_mon, value.tm_mday)
    return None


def short_text(summary):
    if summary is None:
        return ""
    text = re.sub(r"<[^>]+>", " ", summary)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > EXCERPT_LENGTH:
        text = text[:EXCERPT_LENGTH] + "…"
    return text


def read_feed(source, downloader, settings):
    fetched = downloader.get(source.url, MAX_FEED_BYTES)
    if fetched.status is None:
        return [], "unreachable"
    if fetched.status >= 400:
        return [], f"HTTP {fetched.status}"
    feed = feedparser.parse(fetched.content)
    if feed.bozo and not feed.entries:
        return [], f"broken feed ({feed.bozo_exception.__class__.__name__})"

    candidates = []
    for entry in feed.entries:
        link = entry.get("link")
        if not link:
            continue
        published = entry_date(entry)
        if not in_date_range(published, settings):
            continue
        candidate = Candidate(url=link, origin="source:" + source.id, language=source.language,
                              title=entry.get("title"), excerpt=short_text(entry.get("summary")),
                              published=published)
        candidates.append(candidate)
    if not feed.entries:
        return [], "empty"
    return candidates, None


def run(state):
    settings = state.config.settings
    downloader = Downloader(settings)
    counts = {"read": 0, "failed": 0, "empty": 0, "links": 0}
    for number, source in enumerate(state.config.sources, start=1):
        stage8_summary.progress(number, len(state.config.sources), "sources")
        if source.type in ("pdf", "html"):
            candidate = Candidate(url=source.url, origin="source:" + source.id, language=source.language,
                                  title=source.name)
            state.candidates.append(candidate)
            counts["read"] += 1
            counts["links"] += 1
            continue

        try:
            candidates, problem = read_feed(source, downloader, settings)
        except Exception as error:
            candidates = []
            problem = "could not read (" + error.__class__.__name__ + ": " + str(error) + ")"
        if problem == "empty":
            log.warning("01a source %s: the feed has 0 entries", source.id)
            counts["empty"] += 1
        elif problem:
            log.warning("01a source %s: %s (%s)", source.id, problem, source.url)
            counts["failed"] += 1
            continue
        counts["read"] += 1
        counts["links"] += len(candidates)
        state.candidates.extend(candidates)
        log.info("01a source %s: %d links", source.id, len(candidates))
    return counts
