import json
import sqlite3

import pytest

import main
from kritis_finder import stage3_download
from tests.conftest import block
from tests.fixtures.examples import EXAMPLES, NOT_RELEVANT, PENDING, RELEVANT, fake_http_get
from tests.helpers import make_config


def example_sources():
    sources = []
    for number, url in enumerate(EXAMPLES, start=1):
        source_type = "html"
        if url.endswith(".pdf"):
            source_type = "pdf"
        language = "en"
        if "golem.de" in url:
            language = "de"
        sources.append({"id": f"example_{number:02d}", "type": source_type, "url": url, "language": language})
    return sources


SOURCES = example_sources()


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    project = tmp_path_factory.mktemp("offline")
    make_config(project, sources=SOURCES)
    patch = pytest.MonkeyPatch()
    block(patch)
    patch.setattr(stage3_download, "http_get", fake_http_get)
    codes = []
    for _ in range(2):
        codes.append(main.main(["--unattended"], config_dir=project / "config", project_dir=project))
    patch.undo()
    folders = sorted((project / "exports").iterdir())
    exports = []
    for folder in folders:
        exports.append(json.loads((folder / "findings.json").read_text(encoding="utf-8")))
    return project, codes, folders, exports


def test_both_runs_finish(two_runs):
    _, codes, folders, _ = two_runs
    assert codes == [0, 0] and len(folders) == 2


def test_first_run_reports_every_relevant_example(two_runs):
    _, _, _, exports = two_runs
    urls = []
    for finding in exports[0]["findings"]:
        urls.append(finding["url"])
    assert sorted(urls) == sorted(RELEVANT)


def test_negative_control_is_not_relevant(two_runs):
    project = two_runs[0]
    connection = sqlite3.connect(project / "data" / "findings.db")
    status = connection.execute("SELECT status FROM documents WHERE url = ?", (NOT_RELEVANT[0],)).fetchone()[0]
    assert status == "not_relevant"


def test_blocked_pages_are_not_retrieved_never_irrelevant(two_runs):
    _, _, _, exports = two_runs
    listed = {}
    for item in exports[0]["not_retrieved"]:
        listed[item["url"]] = item["reason"]
    assert listed == PENDING


def test_every_finding_has_source_sectors_words_and_date(two_runs):
    _, _, folders, exports = two_runs
    for finding in exports[0]["findings"]:
        assert finding["source"] and finding["sectors"] and finding["date_found"]
        for passage in finding["passages"]:
            assert passage["incident_terms"]
        assert (folders[0] / finding["local_file"]).is_file()
        if finding["text_file"]:
            assert (folders[0] / finding["text_file"]).is_file()


def test_abw_waterworks_pages_in_the_export(two_runs):
    _, _, _, exports = two_runs
    abw_findings = []
    for finding in exports[0]["findings"]:
        if "abw.gov.pl" in finding["url"]:
            abw_findings.append(finding)
    abw = abw_findings[0]
    page_numbers = set()
    for passage in abw["passages"]:
        for page in passage["pages"]:
            page_numbers.add(page)
    assert {36, 37} <= page_numbers


def test_second_run_reports_nothing_new(two_runs):
    _, _, _, exports = two_runs
    assert exports[1]["findings"] == []
    assert len(exports[1]["not_retrieved"]) == len(PENDING)
