import hashlib
from datetime import date, datetime
from pathlib import Path

import yaml

from kritis_finder.models import Config, Query, Settings, Source

LANGUAGES = ("de", "en")
SOURCE_TYPES = ("feed", "pdf", "html")
QUERY_PARTS = ("combinations", "reports", "extra")
SEARCH_MODES = ("curated", "generated", "both")
KEYWORD_SECTIONS = ("sectors", "incidents", "context")
SINGULAR = {"sectors": "sector", "incidents": "incident", "context": "context"}
MIN_QUERIES = 20

DEFAULT_SETTINGS = {
    "run": {
        "languages": ["de", "en"],
    },
    "network": {
        "timeout_seconds": 30,
        "retries": 2,
        "pause_per_host_seconds": 2,
        "max_file_size_mb": 100,
        "parallel_downloads": 5,
    },
    "search": {
        "mode": "curated",
        "result_pages_per_query": 10,
        "max_queries_per_run": None,
        "pause_between_queries_seconds": 5,
        "pause_between_pages_seconds": 3,
    },
    "date_filter": {
        "published_from": None,
        "published_until": None,
    },
    "paths": {
        "database": "data/findings.db",
        "exports": "exports/",
        "logs": "data/logs/",
        "temp": "data/tmp/",
        "browser_profile": "data/browser_profile/",
    },
}

ZERO_ALLOWED = ("retries",)
WHOLE_NUMBERS = ("retries", "result_pages_per_query", "max_queries_per_run", "parallel_downloads")


class ConfigError(Exception):
    def __init__(self, errors, warnings):
        super().__init__(f"{len(errors)} config error(s)")
        self.errors = errors
        self.warnings = warnings


def load_config(config_dir, project_dir, attended):
    config_dir = Path(config_dir)
    errors = []
    warnings = []

    sources_data = read_yaml(config_dir / "sources.yaml", errors)
    queries_data = read_yaml(config_dir / "queries.yaml", errors)
    keywords_data = read_yaml(config_dir / "keywords.yaml", errors)
    settings_data = read_yaml(config_dir / "settings.yaml", errors)

    sources = []
    if sources_data is not None:
        sources = check_sources(sources_data, errors)
    queries = []
    if queries_data is not None:
        queries = check_queries(queries_data, errors, warnings)
    if keywords_data is not None:
        check_keywords(keywords_data, errors, warnings)
    settings = None
    if settings_data is not None:
        settings = check_settings(settings_data, Path(project_dir), errors)

    if errors:
        raise ConfigError(errors, warnings)

    return Config(
        attended=attended,
        settings=settings,
        sources=filter_by_language(sources, settings.languages),
        queries=filter_by_language(queries, settings.languages),
        keywords=keywords_data,
        keyword_fingerprint=file_fingerprint(config_dir / "keywords.yaml"),
        project_dir=Path(project_dir),
        warnings=warnings,
    )


def read_yaml(path, errors):
    if not path.is_file():
        errors.append(f"{path.name}: file is missing")
        return None
    try:
        with open(path, encoding="utf-8") as file:
            data = yaml.safe_load(file)
    except yaml.YAMLError as problem:
        where = ""
        if hasattr(problem, "problem_mark") and problem.problem_mark is not None:
            where = ", line " + str(problem.problem_mark.line + 1)
        errors.append(path.name + where + ": could not read the file (YAML syntax)")
        return None
    except UnicodeDecodeError:
        errors.append(f"{path.name}: could not read the file (not UTF-8)")
        return None
    if data is None:
        return {}
    return data


def file_fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_sources(data, errors):
    entries = None
    if isinstance(data, dict):
        entries = data.get("sources")
    if entries is None:
        errors.append("sources.yaml: no 'sources:' list found")
        return []
    if not isinstance(entries, list):
        errors.append("sources.yaml: 'sources' must be a list")
        return []

    sources = []
    seen_ids = set()
    for number, entry in enumerate(entries, start=1):
        source = check_source(number, entry, seen_ids, errors)
        if source is not None:
            sources.append(source)
    return sources


def check_source(number, entry, seen_ids, errors):
    if not isinstance(entry, dict):
        errors.append(f"sources.yaml, source #{number}: not a list entry with fields")
        return None
    complete = True
    for field_name in ("id", "type", "url", "language"):
        if not entry.get(field_name):
            errors.append(f"sources.yaml, source #{number}: '{field_name}' is missing")
            complete = False
    if not complete:
        return None

    source_id = str(entry["id"])
    source_type = str(entry["type"])
    url = str(entry["url"])
    language = str(entry["language"])
    count_before = len(errors)
    if source_id in seen_ids:
        errors.append(f"sources.yaml: id '{source_id}' is used twice")
    seen_ids.add(source_id)
    if source_type not in SOURCE_TYPES:
        errors.append(f"sources.yaml, source '{source_id}': type '{source_type}' unknown (use feed, pdf or html)")
    if language not in LANGUAGES:
        errors.append(f"sources.yaml, source '{source_id}': language '{language}' not supported (use de or en)")
    if not url.startswith("http://") and not url.startswith("https://"):
        errors.append(f"sources.yaml, source '{source_id}': url '{url}' must start with https://")
    if len(errors) > count_before:
        return None

    name = source_id
    if entry.get("name"):
        name = str(entry["name"])
    return Source(id=source_id, name=name, type=source_type, url=url, language=language)


def check_queries(data, errors, warnings):
    if not isinstance(data, dict):
        errors.append("queries.yaml: expected the languages de: and en: at the top")
        return []

    queries = []
    seen = set()
    for language, parts in data.items():
        if language not in LANGUAGES:
            errors.append(f"queries.yaml: '{language}' is not a supported language")
            continue
        if parts is None:
            continue
        if not isinstance(parts, dict):
            errors.append(f"queries.yaml, {language}: expected combinations, reports and extra")
            continue
        for part, content in parts.items():
            if part not in QUERY_PARTS:
                errors.append(f"queries.yaml: '{language}.{part}' unknown (use combinations, reports or extra)")
                continue
            if content is None:
                continue
            for text in query_texts(language, part, content, errors):
                key = (language, text.lower())
                if key not in seen:
                    seen.add(key)
                    queries.append(Query(text=text, language=language, part=part))

    if len(queries) < MIN_QUERIES:
        warnings.append(f"queries.yaml: only {len(queries)} queries configured; "
                        f"the application requires at least {MIN_QUERIES}")
    return queries


def query_texts(language, part, content, errors):
    texts = []
    if part == "combinations":
        if not isinstance(content, dict):
            errors.append(f"queries.yaml, {language}.combinations: expected 'phrase: [incident words]' lines")
            return []
        for phrase, incidents in content.items():
            if not incidents:
                errors.append(f"queries.yaml, {language}.combinations '{phrase}': no incident words")
                continue
            if isinstance(incidents, str):
                incidents = [incidents]
            for incident in incidents:
                texts.append(f"{phrase} {incident}")
    else:
        if not isinstance(content, list):
            errors.append(f"queries.yaml, {language}.{part}: expected a list")
            return []
        for text in content:
            if not text:
                errors.append(f"queries.yaml, {language}.{part}: empty query")
                continue
            if part == "reports":
                texts.append(f"{text} filetype:pdf")
            else:
                texts.append(str(text))
    return texts


def check_keywords(data, errors, warnings):
    if not isinstance(data, dict):
        errors.append("keywords.yaml: expected sectors:, incidents: and context: at the top")
        return
    for section in KEYWORD_SECTIONS:
        groups = data.get(section)
        if not isinstance(groups, dict) or not groups:
            errors.append(f"keywords.yaml: '{section}:' is missing or empty")
            continue
        for name, group in groups.items():
            label = f"keywords.yaml, {SINGULAR[section]} '{name}'"
            if not isinstance(group, dict):
                errors.append(f"{label}: expected de: and en: lists")
                continue
            for language in LANGUAGES:
                terms = group.get(language)
                if not terms or not isinstance(terms, list):
                    errors.append(f"{label}: '{language}' list missing")
                    continue
                check_terms(label, language, terms, errors, warnings)


def check_terms(label, language, terms, errors, warnings):
    seen = set()
    for term in terms:
        if term is None or not str(term).strip():
            errors.append(f"{label}, {language}: empty term")
            continue
        key = str(term).strip().lower()
        if key in seen:
            warnings.append(f"{label}, {language}: '{term}' listed twice")
        seen.add(key)


def check_settings(data, project_dir, errors):
    if not isinstance(data, dict):
        errors.append("settings.yaml: expected sections run:, network:, search:, date_filter:, paths:")
        return None
    values = setting_values(data, errors)

    count_before = len(errors)
    values["languages"] = validate_run_languages(values["languages"], errors)
    for section in ("network", "search"):
        for name in DEFAULT_SETTINGS[section]:
            if name != "mode":
                check_number(section, name, values[name], errors)
    if values["mode"] not in SEARCH_MODES:
        errors.append(f"settings.yaml: search.mode '{values['mode']}' unknown (use curated, generated or both)")
    published_from = read_date("published_from", values["published_from"], errors)
    published_until = read_date("published_until", values["published_until"], errors)
    if published_from and published_until and published_from > published_until:
        errors.append(f"settings.yaml, date_filter: published_from {published_from} "
                      f"is after published_until {published_until}")
    if len(errors) > count_before:
        return None
    return make_settings(values, published_from, published_until, project_dir)


def make_settings(values, published_from, published_until, project_dir):
    return Settings(
        languages=values["languages"],
        timeout_seconds=values["timeout_seconds"],
        retries=values["retries"],
        pause_per_host_seconds=values["pause_per_host_seconds"],
        max_file_size_mb=values["max_file_size_mb"],
        parallel_downloads=values["parallel_downloads"],
        mode=values["mode"],
        result_pages_per_query=values["result_pages_per_query"],
        max_queries_per_run=values["max_queries_per_run"],
        pause_between_queries_seconds=values["pause_between_queries_seconds"],
        pause_between_pages_seconds=values["pause_between_pages_seconds"],
        published_from=published_from,
        published_until=published_until,
        database=project_dir / values["database"],
        exports=project_dir / values["exports"],
        logs=project_dir / values["logs"],
        temp=project_dir / values["temp"],
        browser_profile=project_dir / values["browser_profile"],
    )


def setting_values(data, errors):
    values = {}
    for section in DEFAULT_SETTINGS:
        for name, default in DEFAULT_SETTINGS[section].items():
            values[name] = default
    for section, content in data.items():
        if section not in DEFAULT_SETTINGS:
            errors.append(f"settings.yaml: unknown setting '{section}' (typo?)")
            continue
        if content is None:
            continue
        if not isinstance(content, dict):
            errors.append(f"settings.yaml: '{section}' must contain settings")
            continue
        for name, value in content.items():
            if name not in DEFAULT_SETTINGS[section]:
                errors.append(f"settings.yaml: unknown setting '{section}.{name}' (typo?)")
            elif value is not None:
                values[name] = value
    return values


def validate_run_languages(value, errors):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or len(value) == 0:
        errors.append("settings.yaml: run.languages must name at least one language (de, en)")
        return []
    languages = []
    for language in value:
        if language not in LANGUAGES:
            errors.append(f"settings.yaml: run.languages: '{language}' not supported (use de or en)")
        elif language not in languages:
            languages.append(language)
    return languages


def filter_by_language(items, languages):
    kept = []
    for item in items:
        if item.language in languages:
            kept.append(item)
    return kept


def check_number(section, name, value, errors):
    if value is None:
        return
    is_number = isinstance(value, int) or isinstance(value, float)
    if isinstance(value, bool) or not is_number:
        errors.append(f"settings.yaml: {section}.{name} must be a number")
        return
    if name in ZERO_ALLOWED:
        if value < 0:
            errors.append(f"settings.yaml: {section}.{name} must be >= 0")
            return
    elif value <= 0:
        errors.append(f"settings.yaml: {section}.{name} must be > 0")
        return
    if name in WHOLE_NUMBERS and not isinstance(value, int):
        errors.append(f"settings.yaml: {section}.{name} must be a whole number")


def read_date(name, value, errors):
    if isinstance(value, datetime):
        errors.append(f"settings.yaml: date_filter.{name} '{value}' must be YYYY-MM-DD (a date without a time)")
        return None
    if value is None or isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        errors.append(f"settings.yaml: date_filter.{name} '{value}' must be YYYY-MM-DD")
        return None
