import logging
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from kritis_finder import db

log = logging.getLogger("kritis_finder")

MAX_TRIES = 5
BLOCKED_REASONS = ("blocked", "consent", "captcha", "paywall")
TRACKING_PARAMETERS = ("fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid", "yclid", "_ga",
                       "at_medium", "at_campaign", "at_custom1", "at_custom2", "at_custom3", "at_custom4")


def is_tracking_parameter(name):
    name = name.lower()
    return name.startswith("utm_") or name in TRACKING_PARAMETERS


def clean_url(url):
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme == "http":
        scheme = "https"
    kept_parameters = []
    for name, value in parse_qsl(parts.query, keep_blank_values=True):
        if not is_tracking_parameter(name):
            kept_parameters.append((name, value))
    return urlunsplit((scheme, parts.netloc.lower(), parts.path, urlencode(kept_parameters), ""))


def register(state, candidate):
    url = clean_url(candidate.url)
    row = state.connection.execute("SELECT id FROM documents WHERE url = ?", (url,)).fetchone()
    if row is not None:
        db.add_origin(state.connection, row["id"], candidate.origin, state.run_id)
        return False

    published = None
    published_from = None
    if candidate.published is not None:
        published = candidate.published.isoformat()
        published_from = "feed"
    cursor = state.connection.execute(
        "INSERT INTO documents (url, language, title, excerpt, published, published_from, first_seen_run_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (url, candidate.language, candidate.title, candidate.excerpt, published, published_from, state.run_id))
    document_id = cursor.lastrowid
    db.add_origin(state.connection, document_id, candidate.origin, state.run_id)
    if candidate.unresolved:
        db.mark_pending(state.connection, document_id, "unresolved", 1)
    return True


def retry_pending(state):
    gave_up = 0
    for row in db.documents_with_status(state.connection, "pending"):
        if row["reason"] == "unresolved":
            if row["first_seen_run_id"] != state.run_id:
                db.mark_failed(state.connection, row["id"], "gave_up", state.run_id)
                gave_up += 1
        elif row["retries"] >= MAX_TRIES:
            db.mark_failed(state.connection, row["id"], "gave_up", state.run_id)
            gave_up += 1
        elif row["reason"] not in BLOCKED_REASONS:
            db.mark_new(state.connection, row["id"])
        elif state.config.attended:
            db.mark_new(state.connection, row["id"])
    return gave_up


def recheck_old_keywords(state):
    state.connection.execute(
        "UPDATE documents SET previous_status = status, status = 'new' "
        "WHERE status IN ('relevant', 'not_relevant') AND reported_in_run IS NULL "
        "AND keyword_fingerprint IS NOT NULL AND keyword_fingerprint != ?",
        (state.config.keyword_fingerprint,))
    state.connection.commit()


def redownload_direct_sources(state):
    for source in state.config.sources:
        if source.type not in ("pdf", "html"):
            continue
        state.connection.execute(
            "UPDATE documents SET previous_status = status, status = 'new' "
            "WHERE status NOT IN ('new', 'pending') AND NOT (status = 'failed' AND reason = 'no_access') "
            "AND id IN (SELECT document_id FROM origins WHERE origin = ?)",
            ("source:" + source.id,))
    state.connection.commit()


def run(state):
    new = 0
    known = 0
    for candidate in state.candidates:
        if register(state, candidate):
            new += 1
        else:
            known += 1
    state.connection.commit()

    gave_up = retry_pending(state)
    recheck_old_keywords(state)
    redownload_direct_sources(state)

    to_download = state.connection.execute("SELECT COUNT(*) FROM documents WHERE status = 'new'").fetchone()[0]
    state.counts["found"] = len(state.candidates)
    log.info("2 register: %d new, %d known, %d to download", new, known, to_download)
    return {"new": new, "known": known, "to download": to_download, "gave up": gave_up}
