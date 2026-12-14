from kritis_finder import db, stage2_register
from kritis_finder.models import Candidate
from kritis_finder.stage2_register import clean_url
from tests.helpers import make_config, make_state, status_of

URL = "https://www.heise.de/news/x.html"


def test_clean_url_example_from_the_design():
    assert clean_url("HTTP://WWW.Heise.de/news/x.html?utm_source=rss#comments") == URL


def test_clean_url_keeps_real_parameters_and_trailing_slash():
    assert clean_url("https://example.org/a/?id=5&fbclid=xyz") == "https://example.org/a/?id=5"


def test_same_link_from_feed_and_search_is_one_row_with_two_origins(tmp_path):
    state = make_state(make_config(tmp_path, sources=[]))
    state.candidates = [Candidate(URL, "source:heise_security", "de"),
                        Candidate("http://www.heise.de/news/x.html?utm_medium=feed", "query:Krankenhaus Cyberangriff", "de")]
    counts = stage2_register.run(state)
    assert counts["new"] == 1 and counts["known"] == 1
    document_id = state.connection.execute("SELECT id FROM documents").fetchone()["id"]
    assert db.origins_of(state.connection, document_id) == ["source:heise_security", "query:Krankenhaus Cyberangriff"]


def test_second_run_on_same_input_registers_nothing_new(tmp_path):
    config = make_config(tmp_path, sources=[])
    first = make_state(config)
    first.candidates = [Candidate(URL, "source:heise_security", "de")]
    stage2_register.run(first)
    first.connection.execute("UPDATE documents SET status = ?, keyword_fingerprint = ? WHERE id = ?",
        ("not_relevant", config.keyword_fingerprint, 1))

    second = make_state(config, first.connection)
    second.candidates = [Candidate(URL, "source:heise_security", "de")]
    counts = stage2_register.run(second)
    assert counts["new"] == 0 and counts["to download"] == 0


def test_outdated_keyword_fingerprint_is_checked_again(tmp_path):
    state = make_state(make_config(tmp_path, sources=[]))
    stage2_register.register(state, Candidate(URL, "source:heise_security", "de"))
    state.connection.execute("UPDATE documents SET status = ?, keyword_fingerprint = ? WHERE id = ?",
        ("not_relevant", "old", 1))
    stage2_register.run(state)
    assert status_of(state.connection, URL) == ("new", None)


def test_reported_document_with_old_fingerprint_is_not_checked_again(tmp_path):
    state = make_state(make_config(tmp_path, sources=[]))
    stage2_register.register(state, Candidate(URL, "source:heise_security", "de"))
    state.connection.execute("UPDATE documents SET status = ?, keyword_fingerprint = ?, reported_in_run = ? WHERE id = ?",
        ("reported", "old", 1, 1))
    stage2_register.run(state)
    assert status_of(state.connection, URL) == ("reported", None)


def test_pending_after_5_tries_gives_up(tmp_path):
    state = make_state(make_config(tmp_path, sources=[]))
    stage2_register.register(state, Candidate(URL, "source:heise_security", "de"))
    state.connection.execute("UPDATE documents SET status = ?, reason = ?, retries = ? WHERE id = ?",
        ("pending", "unreachable", 5, 1))
    counts = stage2_register.run(state)
    assert status_of(state.connection, URL) == ("failed", "gave_up")
    assert counts["gave up"] == 1


def test_blocked_link_is_retried_only_in_attended_runs(tmp_path):
    for attended, expected in ((False, "pending"), (True, "new")):
        folder = tmp_path / str(attended)
        state = make_state(make_config(folder, sources=[], attended=attended))
        stage2_register.register(state, Candidate(URL, "source:heise_security", "de"))
        state.connection.execute("UPDATE documents SET status = ?, reason = ?, retries = ? WHERE id = ?",
            ("pending", "consent", 1, 1))
        stage2_register.run(state)
        assert status_of(state.connection, URL)[0] == expected


def test_clean_url_removes_bbc_feed_tracking():
    assert clean_url("https://www.bbc.co.uk/news/x?at_medium=RSS&at_campaign=rss") == "https://www.bbc.co.uk/news/x"
