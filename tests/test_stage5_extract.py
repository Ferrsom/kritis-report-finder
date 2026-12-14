import json
import shutil
from datetime import date

from kritis_finder import db, stage5_extract
from kritis_finder.models import Candidate
from kritis_finder.stage2_register import register
from kritis_finder.stage5_extract import clean_text, in_date_range, pdf_pages, web_text
from tests.fixtures.examples import EXAMPLES, GOLEM_ARTICLE, PDFS
from tests.helpers import make_config, make_state


def test_radiflow_line_break_is_joined():
    pages, _ = pdf_pages(PDFS / "Radiflow-Transportation-Use-Case-Jan22-1.pdf")
    assert "ransomware attack" in pages[0].lower()


def test_hyphen_at_line_end_is_joined():
    assert clean_text("Ransom-\nware   attack\non\nthe grid") == "Ransomware attack on the grid"


def test_occrp_and_csis_article_text():
    occrp, _, _ = web_text(EXAMPLES["https://www.occrp.org/en/news/experts-warn-of-rising-cyber-threats-to-europes-infrastructure"][2]
                           .read_text(encoding="utf-8"))
    assert "Equinor" in occrp
    csis, _, _ = web_text(EXAMPLES["https://www.csis.org/programs/strategic-technologies-program/significant-cyber-incidents"][2]
                          .read_text(encoding="utf-8"))
    assert "significant cyber incidents" in csis.lower()


def test_golem_article_text_and_date():
    text, published, title = web_text(GOLEM_ARTICLE.read_text(encoding="utf-8"))
    assert "Senatsverwaltung" in text
    assert published == date(2026, 8, 18)
    assert "Hackerangriff" in title


def test_page_without_date_is_unknown_and_kept(tmp_path):
    state = make_state(make_config(tmp_path, sources=[], settings={"date_filter": {"published_from": "2026-01-01"}}))
    page = tmp_path / "page.html"
    page.write_text("<html><body><article><p>" + "Ein Cyberangriff traf das Wasserwerk. " * 20 +
                    "</p></article></body></html>", encoding="utf-8")
    register(state, Candidate("https://example.org/no-date", "source:x", "de"))
    state.connection.execute("UPDATE documents SET status = ?, file_path = ? WHERE id = ?",
        ("retrieved", str(page), 1))
    stage5_extract.run(state)
    row = state.connection.execute("SELECT status, published_from FROM documents").fetchone()
    assert (row["status"], row["published_from"]) == ("extracted", "unknown")


def test_date_filter():
    settings = make_settings(published_from=date(2025, 1, 1), published_until=None)
    assert in_date_range(date(2026, 3, 1), settings)
    assert not in_date_range(date(2024, 12, 31), settings)
    assert in_date_range(None, settings)
    assert in_date_range(date(1990, 1, 1), make_settings(None, None))


def make_settings(published_from, published_until):
    class Settings:
        pass
    settings = Settings()
    settings.published_from = published_from
    settings.published_until = published_until
    return settings


def test_old_pdf_is_out_of_range(tmp_path):
    state = make_state(make_config(tmp_path, sources=[], settings={"date_filter": {"published_from": "2025-01-01"}}))
    register(state, Candidate("https://example.org/old.pdf", "source:x", "en"))
    copy = tmp_path / "old.pdf"
    shutil.copyfile(PDFS / "Advisory-for-hospitals.pdf", copy)
    state.connection.execute("UPDATE documents SET status = ?, file_path = ? WHERE id = ?",
        ("retrieved", str(copy), 1))
    stage5_extract.run(state)
    row = state.connection.execute("SELECT status, published, published_from FROM documents").fetchone()
    assert tuple(row) == ("out_of_range", "2020-05-06", "pdf_metadata")


def test_identical_text_under_two_urls_is_one_document(tmp_path):
    state = make_state(make_config(tmp_path, sources=[]))
    source = EXAMPLES["https://www.bbc.com/news/articles/c6eq49zyx7p4o"][2]
    for number, url in enumerate(("https://www.bbc.com/news/a", "https://www.bbc.co.uk/news/a"), start=1):
        copy = tmp_path / f"{number}.html"
        shutil.copyfile(source, copy)
        register(state, Candidate(url, f"query:fridges {number}", "en"))
        state.connection.execute("UPDATE documents SET status = ?, file_path = ? WHERE id = ?",
            ("retrieved", str(copy), number))
    stage5_extract.run(state)
    second = state.connection.execute("SELECT status, same_as FROM documents WHERE id = 2").fetchone()
    assert tuple(second) == ("duplicate", 1)
    assert "query:fridges 2" in db.origins_of(state.connection, 1)


def test_text_is_saved_per_page(tmp_path):
    state = make_state(make_config(tmp_path, sources=[]))
    register(state, Candidate("https://example.org/r.pdf", "source:x", "en"))
    copy = tmp_path / "r.pdf"
    shutil.copyfile(PDFS / "Radiflow-Transportation-Use-Case-Jan22-1.pdf", copy)
    state.connection.execute("UPDATE documents SET status = ?, file_path = ? WHERE id = ?",
        ("retrieved", str(copy), 1))
    stage5_extract.run(state)
    row = state.connection.execute("SELECT text_path FROM documents").fetchone()
    assert len(json.loads(open(row["text_path"], encoding="utf-8").read())) == 5


def test_page_in_an_older_encoding_keeps_its_umlauts(tmp_path):
    state = make_state(make_config(tmp_path, sources=[]))
    page = tmp_path / "page.html"
    html = ('<html><head><meta charset="iso-8859-1"></head><body><article><p>'
            + "Nach dem Cyberangriff gab es Störungen in der Wasserversorgung in Lübeck. " * 20
            + "</p></article></body></html>")
    page.write_bytes(html.encode("latin-1"))
    register(state, Candidate("https://example.org/latin1", "source:x", "de"))
    state.connection.execute("UPDATE documents SET status = ?, file_path = ? WHERE id = ?",
        ("retrieved", str(page), 1))
    stage5_extract.run(state)
    row = state.connection.execute("SELECT text_path FROM documents").fetchone()
    text = json.loads(open(row["text_path"], encoding="utf-8").read())[0]
    assert "Störungen" in text and "Lübeck" in text
