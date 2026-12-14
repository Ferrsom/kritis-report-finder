import shutil
from pathlib import Path

import pytest
import yaml

from kritis_finder.stage0_config import ConfigError, load_config

PROJECT_DIR = Path(__file__).resolve().parent.parent
REAL_CONFIG = PROJECT_DIR / "config"


@pytest.fixture
def config_dir(tmp_path):
    folder = tmp_path / "config"
    shutil.copytree(REAL_CONFIG, folder)
    return folder


def read(folder, name):
    return yaml.safe_load((folder / name).read_text(encoding="utf-8"))


def write(folder, name, data):
    (folder / name).write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def load(folder, tmp_path):
    return load_config(folder, tmp_path, attended=True)


def errors_of(folder, tmp_path):
    with pytest.raises(ConfigError) as problem:
        load(folder, tmp_path)
    return problem.value.errors


def test_real_config_loads(tmp_path):
    config = load_config(REAL_CONFIG, tmp_path, attended=True)
    assert len(config.sources) == 25
    assert len(config.queries) == 397
    assert config.warnings == []
    assert config.settings.result_pages_per_query == 10
    assert config.settings.database == tmp_path / "data/findings.db"
    assert len(config.keyword_fingerprint) == 64


def test_queries_are_built_in_order(tmp_path):
    config = load_config(REAL_CONFIG, tmp_path, attended=True)
    first = config.queries[0]
    assert (first.text, first.language, first.part) == ("critical infrastructure cyberattack", "en", "combinations")
    reports = []
    for query in config.queries:
        if query.part == "reports":
            reports.append(query.text)
    for text in reports:
        assert text.endswith(" filetype:pdf")
    assert "BSI Lagebericht IT-Sicherheit filetype:pdf" in reports


def test_new_source_and_query_only_in_yaml(config_dir, tmp_path):
    sources = read(config_dir, "sources.yaml")
    sources["sources"].append({"id": "new_feed", "type": "feed", "url": "https://example.org/feed.xml",
                               "language": "de"})
    write(config_dir, "sources.yaml", sources)
    queries = read(config_dir, "queries.yaml")
    queries["de"]["extra"].append("Testanfrage Stromnetz Sabotage")
    write(config_dir, "queries.yaml", queries)

    config = load(config_dir, tmp_path)
    source_ids = []
    for source in config.sources:
        source_ids.append(source.id)
    query_texts = []
    for query in config.queries:
        query_texts.append(query.text)
    assert "new_feed" in source_ids
    assert "Testanfrage Stromnetz Sabotage" in query_texts


def test_missing_settings_use_defaults(config_dir, tmp_path):
    write(config_dir, "settings.yaml", {"search": {"result_pages_per_query": 30}})
    settings = load(config_dir, tmp_path).settings
    assert settings.result_pages_per_query == 30
    assert settings.timeout_seconds == 30
    assert settings.mode == "curated"


def change_source(folder, number, **fields):
    data = read(folder, "sources.yaml")
    data["sources"][number].update(fields)
    write(folder, "sources.yaml", data)
    return data["sources"][number]["id"]


def test_source_field_missing(config_dir, tmp_path):
    data = read(config_dir, "sources.yaml")
    del data["sources"][3]["url"]
    write(config_dir, "sources.yaml", data)
    assert "sources.yaml, source #4: 'url' is missing" in errors_of(config_dir, tmp_path)


def test_source_id_twice(config_dir, tmp_path):
    change_source(config_dir, 1, id="heise_security")
    assert "sources.yaml: id 'heise_security' is used twice" in errors_of(config_dir, tmp_path)


def test_source_type_unknown(config_dir, tmp_path):
    source_id = change_source(config_dir, 0, type="rss")
    assert (f"sources.yaml, source '{source_id}': type 'rss' unknown (use feed, pdf or html)"
            in errors_of(config_dir, tmp_path))


def test_source_language_unknown(config_dir, tmp_path):
    source_id = change_source(config_dir, 0, language="pl")
    assert (f"sources.yaml, source '{source_id}': language 'pl' not supported (use de or en)"
            in errors_of(config_dir, tmp_path))


def test_source_url_without_https(config_dir, tmp_path):
    source_id = change_source(config_dir, 0, url="www.bsi.bund.de")
    assert (f"sources.yaml, source '{source_id}': url 'www.bsi.bund.de' must start with https://"
            in errors_of(config_dir, tmp_path))


def test_query_language_unknown(config_dir, tmp_path):
    data = read(config_dir, "queries.yaml")
    data["fr"] = {"extra": ["cyberattaque"]}
    write(config_dir, "queries.yaml", data)
    assert "queries.yaml: 'fr' is not a supported language" in errors_of(config_dir, tmp_path)


def test_query_part_unknown(config_dir, tmp_path):
    data = read(config_dir, "queries.yaml")
    data["en"]["extras"] = ["something"]
    write(config_dir, "queries.yaml", data)
    assert "queries.yaml: 'en.extras' unknown (use combinations, reports or extra)" in errors_of(config_dir, tmp_path)


def test_combination_without_incident_words(config_dir, tmp_path):
    data = read(config_dir, "queries.yaml")
    data["en"]["combinations"]["hospital"] = []
    write(config_dir, "queries.yaml", data)
    assert "queries.yaml, en.combinations 'hospital': no incident words" in errors_of(config_dir, tmp_path)


def test_keyword_list_missing(config_dir, tmp_path):
    data = read(config_dir, "keywords.yaml")
    del data["sectors"]["water"]["en"]
    write(config_dir, "keywords.yaml", data)
    assert "keywords.yaml, sector 'water': 'en' list missing" in errors_of(config_dir, tmp_path)


def test_keyword_empty_term(config_dir, tmp_path):
    data = read(config_dir, "keywords.yaml")
    data["sectors"]["energy"]["de"].append("")
    write(config_dir, "keywords.yaml", data)
    assert "keywords.yaml, sector 'energy', de: empty term" in errors_of(config_dir, tmp_path)


@pytest.mark.parametrize("settings, message", [
    ({"network": {"timeout_seconds": 0}}, "settings.yaml: network.timeout_seconds must be > 0"),
    ({"network": {"timeout_seconds": "fast"}}, "settings.yaml: network.timeout_seconds must be a number"),
    ({"search": {"mode": "all"}}, "settings.yaml: search.mode 'all' unknown (use curated, generated or both)"),
    ({"date_filter": {"published_from": "2026-05-01", "published_until": "2026-01-01"}},
     "settings.yaml, date_filter: published_from 2026-05-01 is after published_until 2026-01-01"),
    ({"date_filter": {"published_from": "1.5.2026"}},
     "settings.yaml: date_filter.published_from '1.5.2026' must be YYYY-MM-DD"),
    ({"network": {"timout_seconds": 10}}, "settings.yaml: unknown setting 'network.timout_seconds' (typo?)"),
    ({"run": {"languages": ["fr"]}}, "settings.yaml: run.languages: 'fr' not supported (use de or en)"),
    ({"run": {"languages": []}}, "settings.yaml: run.languages must name at least one language (de, en)"),
])
def test_settings_errors(config_dir, tmp_path, settings, message):
    write(config_dir, "settings.yaml", settings)
    assert message in errors_of(config_dir, tmp_path)


def test_one_language_keeps_only_its_sources_and_queries(config_dir, tmp_path):
    write(config_dir, "settings.yaml", {"run": {"languages": "de"}})
    config = load(config_dir, tmp_path)
    assert config.settings.languages == ["de"]
    assert len(config.sources) > 0 and len(config.queries) > 0
    for source in config.sources:
        assert source.language == "de"
    for query in config.queries:
        assert query.language == "de"


def test_file_missing(config_dir, tmp_path):
    (config_dir / "queries.yaml").unlink()
    assert "queries.yaml: file is missing" in errors_of(config_dir, tmp_path)


def test_yaml_syntax_error_gives_line(config_dir, tmp_path):
    text = (config_dir / "keywords.yaml").read_text(encoding="utf-8").splitlines()
    text[41] = "  broken: [unclosed"
    (config_dir / "keywords.yaml").write_text("\n".join(text), encoding="utf-8")
    errors = errors_of(config_dir, tmp_path)
    syntax_error_found = False
    for error in errors:
        if error.startswith("keywords.yaml, line ") and error.endswith("could not read the file (YAML syntax)"):
            syntax_error_found = True
    assert syntax_error_found


def test_all_errors_reported_at_once(config_dir, tmp_path):
    change_source(config_dir, 0, language="pl")
    write(config_dir, "settings.yaml", {"network": {"timout_seconds": 10}})
    assert len(errors_of(config_dir, tmp_path)) == 2


def test_too_few_queries_is_a_warning(config_dir, tmp_path):
    write(config_dir, "queries.yaml", {"en": {"extra": ["one query", "another query"]}})
    config = load(config_dir, tmp_path)
    assert "queries.yaml: only 2 queries configured; the application requires at least 20" in config.warnings


def test_term_twice_is_a_warning(config_dir, tmp_path):
    data = read(config_dir, "keywords.yaml")
    data["sectors"]["health"]["en"].append(data["sectors"]["health"]["en"][0])
    write(config_dir, "keywords.yaml", data)
    term = data["sectors"]["health"]["en"][0]
    config = load(config_dir, tmp_path)
    assert f"keywords.yaml, sector 'health', en: '{term}' listed twice" in config.warnings


def test_date_with_a_time_is_a_config_error(config_dir, tmp_path):
    (config_dir / "settings.yaml").write_text("date_filter:\n  published_from: 2026-05-01 10:00:00\n"
                                              "  published_until: 2026-06-01\n", encoding="utf-8")
    assert ("settings.yaml: date_filter.published_from '2026-05-01 10:00:00' must be YYYY-MM-DD "
            "(a date without a time)") in errors_of(config_dir, tmp_path)
