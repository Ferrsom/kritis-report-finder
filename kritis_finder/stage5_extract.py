import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pypdfium2 as pdfium
import trafilatura

from kritis_finder import db, stage8_summary

log = logging.getLogger("kritis_finder")


@dataclass
class Extracted:
    pages: list
    title: str | None
    date: date | None
    date_from: str


def clean_text(text):
    text = re.sub(r"(\w)-[ \t]*\n[ \t]*(\w)", r"\1\2", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def pdf_pages(path):
    pdf = pdfium.PdfDocument(str(path))
    try:
        pages = []
        for page in pdf:
            text = page.get_textpage().get_text_range()
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            pages.append(clean_text(text))
        metadata = pdf.get_metadata_dict()
    finally:
        pdf.close()
    return pages, metadata


def pdf_date(metadata):
    for key in ("CreationDate", "ModDate"):
        value = metadata.get(key)
        if not value:
            continue
        match = re.search(r"(\d{4})(\d{2})(\d{2})", str(value))
        if match is None:
            continue
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            continue
    return None


def pdf_title(metadata):
    title = metadata.get("Title")
    if isinstance(title, str) and title.strip() != "":
        return title.strip()
    return None


def read_pdf(path):
    pages, metadata = pdf_pages(path)
    return Extracted(pages, pdf_title(metadata), pdf_date(metadata), "pdf_metadata")


def web_text(html):
    text = trafilatura.extract(html)
    if text is None:
        text = ""
    metadata = trafilatura.extract_metadata(html)
    found_date = None
    title = None
    if metadata is not None:
        title = metadata.title
        if metadata.date:
            try:
                found_date = datetime.strptime(metadata.date[:10], "%Y-%m-%d").date()
            except ValueError:
                found_date = None
    return clean_text(text), found_date, title


def read_web_page(path):
    text, found_date, title = web_text(path.read_bytes())
    return Extracted([text], title, found_date, "page_metadata")


def in_date_range(published, settings):
    if published is None:
        return True
    if settings.published_from is None and settings.published_until is None:
        return True
    if settings.published_from is not None and published < settings.published_from:
        return False
    until = settings.published_until
    if until is None:
        until = date.today()
    return published <= until


def publication_date(row, extracted):
    if row["published_from"] == "feed" and row["published"]:
        return date.fromisoformat(row["published"]), "feed"
    if extracted.date is not None:
        return extracted.date, extracted.date_from
    return None, "unknown"


def find_identical_document(connection, content_hash, document_id):
    return connection.execute(
        "SELECT id FROM documents WHERE content_hash = ? AND id != ? AND same_as IS NULL "
        "AND status NOT IN ('failed', 'duplicate')", (content_hash, document_id)).fetchone()


def link_to_identical_document(state, row, twin_id):
    db.mark_duplicate(state.connection, row["id"], twin_id)
    for origin in db.origins_of(state.connection, row["id"]):
        db.add_origin(state.connection, twin_id, origin, state.run_id)
    db.add_origin(state.connection, twin_id, "same_text:" + row["url"], state.run_id)
    state.connection.commit()


def has_text(pages):
    for page in pages:
        if page != "":
            return True
    return False


def extract_document(state, row):
    path = Path(row["file_path"])
    if path.suffix == ".pdf":
        extracted = read_pdf(path)
    else:
        extracted = read_web_page(path)
    if not has_text(extracted.pages):
        db.mark_failed(state.connection, row["id"], "empty", state.run_id)
        return "empty"

    title = extracted.title
    if title is None:
        title = row["title"]
    published, published_from = publication_date(row, extracted)
    published_text = None
    if published is not None:
        published_text = published.isoformat()

    text_path = path.with_suffix(".text.json")
    text_path.write_text(json.dumps(extracted.pages, ensure_ascii=False), encoding="utf-8")
    content_hash = hashlib.sha256("\n".join(extracted.pages).encode("utf-8")).hexdigest()
    status = "extracted"
    if not in_date_range(published, state.config.settings):
        status = "out_of_range"
    db.save_extraction(state.connection, row["id"], status, title, published_text, published_from, text_path,
                       content_hash)

    twin = find_identical_document(state.connection, content_hash, row["id"])
    if twin is not None:
        link_to_identical_document(state, row, twin["id"])
        return "duplicate"
    return status


def run(state):
    counts = {"extracted": 0, "out_of_range": 0, "empty": 0, "duplicate": 0, "unreadable": 0}
    documents = db.documents_with_status(state.connection, "retrieved")
    for number, row in enumerate(documents, start=1):
        stage8_summary.progress(number, len(documents), "documents")
        try:
            outcome = extract_document(state, row)
        except Exception as error:
            log.warning("05 extract %s: could not read the file (%s)", row["url"], error)
            db.mark_failed(state.connection, row["id"], "unreadable", state.run_id)
            outcome = "unreadable"
        counts[outcome] += 1
        log.info("05 extract %s %s", row["url"], outcome)
    return counts
