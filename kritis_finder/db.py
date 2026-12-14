import json
import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id                  INTEGER PRIMARY KEY,
    started             TEXT NOT NULL,
    finished            TEXT,
    mode                TEXT NOT NULL,
    keyword_fingerprint TEXT NOT NULL,
    settings            TEXT,
    counts              TEXT
);

CREATE TABLE IF NOT EXISTS search_queries (
    id          INTEGER PRIMARY KEY,
    text        TEXT NOT NULL,
    language    TEXT NOT NULL,
    part        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'done',
    last_run_id INTEGER REFERENCES runs(id),
    UNIQUE (text, language)
);

CREATE TABLE IF NOT EXISTS documents (
    id                  INTEGER PRIMARY KEY,
    url                 TEXT NOT NULL UNIQUE,
    language            TEXT,
    title               TEXT,
    excerpt             TEXT,
    published           TEXT,
    published_from      TEXT,
    status              TEXT NOT NULL DEFAULT 'new',
    previous_status     TEXT,
    reason              TEXT,
    retries             INTEGER NOT NULL DEFAULT 0,
    content_hash        TEXT,
    file_path           TEXT,
    text_path           TEXT,
    evidence            TEXT,
    keyword_fingerprint TEXT,
    same_as             INTEGER REFERENCES documents(id),
    first_seen_run_id   INTEGER REFERENCES runs(id),
    failed_in_run       INTEGER REFERENCES runs(id),
    reported_in_run     INTEGER REFERENCES runs(id)
);

CREATE TABLE IF NOT EXISTS origins (
    document_id INTEGER NOT NULL REFERENCES documents(id),
    origin      TEXT NOT NULL,
    run_id      INTEGER NOT NULL REFERENCES runs(id),
    PRIMARY KEY (document_id, origin)
);
"""


def connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(SCHEMA)
    return connection


def now():
    return datetime.now().isoformat(timespec="seconds")


def start_run(connection, mode, keyword_fingerprint, settings):
    cursor = connection.execute(
        "INSERT INTO runs (started, mode, keyword_fingerprint, settings) VALUES (?, ?, ?, ?)",
        (now(), mode, keyword_fingerprint, json.dumps(settings, default=str)),
    )
    connection.commit()
    return cursor.lastrowid


def finish_run(connection, run_id, counts):
    connection.execute(
        "UPDATE runs SET finished = ?, counts = ? WHERE id = ?",
        (now(), json.dumps(counts, default=str), run_id),
    )
    connection.commit()


def documents_with_status(connection, status):
    return connection.execute("SELECT * FROM documents WHERE status = ? ORDER BY id", (status,)).fetchall()


def origins_of(connection, document_id):
    rows = connection.execute("SELECT origin FROM origins WHERE document_id = ? ORDER BY rowid", (document_id,))
    origins = []
    for row in rows:
        origins.append(row["origin"])
    return origins


def add_origin(connection, document_id, origin, run_id):
    connection.execute("INSERT OR IGNORE INTO origins (document_id, origin, run_id) VALUES (?, ?, ?)",
                       (document_id, origin, run_id))


def mark_new(connection, document_id):
    connection.execute("UPDATE documents SET status = 'new' WHERE id = ?", (document_id,))
    connection.commit()


def mark_retrieved(connection, document_id, file_path):
    connection.execute("UPDATE documents SET status = 'retrieved', reason = NULL, previous_status = NULL, "
                       "file_path = ? WHERE id = ?", (str(file_path), document_id))
    connection.commit()


def mark_pending(connection, document_id, reason, retries):
    connection.execute("UPDATE documents SET status = 'pending', reason = ?, retries = ? WHERE id = ?",
                       (reason, retries, document_id))
    connection.commit()


def mark_failed(connection, document_id, reason, run_id):
    connection.execute("UPDATE documents SET status = 'failed', reason = ?, failed_in_run = ? WHERE id = ?",
                       (reason, run_id, document_id))
    connection.commit()


def restore_previous_status(connection, document_id, previous_status):
    connection.execute("UPDATE documents SET status = ?, previous_status = NULL WHERE id = ?",
                       (previous_status, document_id))
    connection.commit()


def set_retries(connection, document_id, retries):
    connection.execute("UPDATE documents SET retries = ? WHERE id = ?", (retries, document_id))
    connection.commit()


def save_extraction(connection, document_id, status, title, published, published_from, text_path, content_hash):
    connection.execute("UPDATE documents SET status = ?, reason = NULL, title = ?, published = ?, "
                       "published_from = ?, text_path = ?, content_hash = ? WHERE id = ?",
                       (status, title, published, published_from, str(text_path), content_hash, document_id))
    connection.commit()


def mark_duplicate(connection, document_id, same_as_id):
    connection.execute("UPDATE documents SET status = 'duplicate', same_as = ? WHERE id = ?",
                       (same_as_id, document_id))
    connection.commit()


def save_assessment(connection, document_id, status, evidence, keyword_fingerprint):
    connection.execute("UPDATE documents SET status = ?, evidence = ?, keyword_fingerprint = ? WHERE id = ?",
                       (status, evidence, keyword_fingerprint, document_id))
    connection.commit()


def mark_reported(connection, document_id, run_id):
    connection.execute("UPDATE documents SET status = 'reported', reported_in_run = ? WHERE id = ?",
                       (run_id, document_id))
    connection.commit()
