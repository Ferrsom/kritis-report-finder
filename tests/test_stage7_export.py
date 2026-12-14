import json

from kritis_finder import db, stage7_export
from kritis_finder.models import Candidate
from kritis_finder.stage2_register import register
from tests.helpers import make_config, make_state

URL = "https://www.golem.de/news/angriff-auf-stadtwerke.html"
EVIDENCE = [{"pages": None, "sectors": {"energy": ["Stadtwerke"]}, "incident_terms": ["Cyberangriff"], "context": {}}]


def relevant_document(state, tmp_path, title="Cyberangriff auf Stadtwerke in Würzburg"):
    register(state, Candidate(URL, "source:golem_security", "de"))
    page = tmp_path / "1.html"
    page.write_text("<html><body>Größere Störung</body></html>", encoding="utf-8")
    text = tmp_path / "1.text.json"
    text.write_text(json.dumps(["Die Stadtwerke Würzburg meldeten einen Cyberangriff. Größere Störung."],
                               ensure_ascii=False), encoding="utf-8")
    state.connection.execute("UPDATE documents SET status = ?, title = ?, file_path = ?, text_path = ?, evidence = ?, published = ?, published_from = ? WHERE id = ?",
        ("relevant", title, str(page), str(text), json.dumps(EVIDENCE), "2026-11-30", "page_metadata", 1))


def findings_of(counts):
    folder = counts["folder"]
    return json.loads(open(f"{folder}/findings.json", encoding="utf-8").read()), folder


def test_all_paths_exist_and_umlauts_survive(tmp_path):
    state = make_state(make_config(tmp_path, sources=[]))
    relevant_document(state, tmp_path)
    data, folder = findings_of(stage7_export.run(state))
    finding = data["findings"][0]
    assert finding["local_file"] == "files/001_golem.de.html"
    assert finding["title"] == "Cyberangriff auf Stadtwerke in Würzburg"
    for key in ("local_file", "text_file"):
        assert (tmp_path / folder / finding[key]).is_file()
    text = open(f"{folder}/{finding['text_file']}", encoding="utf-8").read()
    assert text.startswith("Title: Cyberangriff auf Stadtwerke in Würzburg\nURL: ")
    assert "Größere Störung" in text
    assert finding["sectors"] == ["energy"] and finding["found_via"] == ["source:golem_security"]


def test_reported_only_once_and_empty_folder_next_run(tmp_path):
    config = make_config(tmp_path, sources=[])
    first = make_state(config)
    relevant_document(first, tmp_path)
    stage7_export.run(first)
    assert first.connection.execute("SELECT status FROM documents").fetchone()[0] == "reported"

    second = make_state(config, first.connection)
    data, folder = findings_of(stage7_export.run(second))
    assert data["findings"] == []


def test_run_stopped_before_reported_is_exported_next_run(tmp_path):
    config = make_config(tmp_path, sources=[])
    first = make_state(config)
    relevant_document(first, tmp_path)
    second = make_state(config, first.connection)
    data, _ = findings_of(stage7_export.run(second))
    assert len(data["findings"]) == 1


def test_pending_link_listed_with_its_tries(tmp_path):
    state = make_state(make_config(tmp_path, sources=[]))
    register(state, Candidate("https://www.sciencedirect.com/x", "query:hospital cyberattack", "en",
                              title="Cyber-Attacks on Hospital Systems", excerpt="Google's snippet"))
    state.connection.execute("UPDATE documents SET status = ?, reason = ?, retries = ? WHERE id = ?",
        ("pending", "captcha", 2, 1))
    data, _ = findings_of(stage7_export.run(state))
    assert data["not_retrieved"] == [{"url": "https://www.sciencedirect.com/x",
                                      "found_via": ["query:hospital cyberattack"],
                                      "title": "Cyber-Attacks on Hospital Systems", "excerpt": "Google's snippet",
                                      "reason": "captcha", "tries": 2}]


def test_folder_name_gets_a_number_if_it_exists(tmp_path):
    state = make_state(make_config(tmp_path, sources=[]))
    first = stage7_export.run_folder(tmp_path / "exports", state.started)
    second = stage7_export.run_folder(tmp_path / "exports", state.started)
    assert second.name == first.name + "_2"


def test_failed_link_is_listed_in_the_run_it_failed(tmp_path):
    config = make_config(tmp_path, sources=[])
    first = make_state(config)
    register(first, Candidate("https://www.theregister.com/x", "source:the_register_security", "en",
                              title="Water utility hit", excerpt="Feed summary"))
    first.connection.execute("UPDATE documents SET status = ?, reason = ?, failed_in_run = ? WHERE id = ?",
        ("failed", "robots", first.run_id, 1))
    data, _ = findings_of(stage7_export.run(first))
    listed = []
    for item in data["not_retrieved"]:
        listed.append((item["url"], item["reason"], item["excerpt"]))
    assert listed == [("https://www.theregister.com/x", "robots", "Feed summary")]
    second = make_state(config, first.connection)
    data, _ = findings_of(stage7_export.run(second))
    assert data["not_retrieved"] == []


def test_a_finding_whose_file_is_missing_does_not_stop_the_export(tmp_path):
    state = make_state(make_config(tmp_path, sources=[]))
    relevant_document(state, tmp_path)
    register(state, Candidate("https://example.org/gone.html", "source:x", "de"))
    state.connection.execute("UPDATE documents SET status = 'relevant', file_path = ?, text_path = ?, evidence = ? "
                             "WHERE id = 2", (str(tmp_path / "gone.html"), str(tmp_path / "gone.text.json"),
                                              json.dumps(EVIDENCE)))
    data, folder = findings_of(stage7_export.run(state))
    assert len(data["findings"]) == 1 and data["findings"][0]["local_file"] == "files/001_golem.de.html"
    assert data["not_retrieved"][0]["url"] == "https://example.org/gone.html"
    assert data["not_retrieved"][0]["reason"] == "export_failed"
