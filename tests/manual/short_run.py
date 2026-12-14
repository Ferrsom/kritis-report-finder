import shutil
import sys
from pathlib import Path

import yaml

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))

import main

ABW = {"id": "abw_report_2024_2025", "type": "pdf", "language": "en",
       "url": "https://www.abw.gov.pl/download/24/4877/InternalSecurityAgencyABW2024-2025Selectedactvities.pdf"}

SIZES = {
    "short": {
        "folder": "short-run",
        "sources": [
            {"id": "the_record", "type": "feed", "url": "https://therecord.media/feed", "language": "en"},
            {"id": "csis_significant_incidents", "type": "html", "language": "en",
             "url": "https://www.csis.org/programs/strategic-technologies-program/significant-cyber-incidents"},
            ABW,
            {"id": "golem_berlin", "type": "html", "language": "de",
             "url": "https://www.golem.de/news/it-sicherheit-hackerangriff-auf-berliner-senatsverwaltungen-2608-212020.html"},
        ],
        "queries": None,
        "settings": {"search": {"max_queries_per_run": 2, "result_pages_per_query": 2}},
    },
    "medium": {
        "folder": "medium-run",
        "sources": [
            {"id": "heise_security", "type": "feed", "url": "https://www.heise.de/security/rss/news-atom.xml",
             "language": "de"},
            {"id": "bleepingcomputer", "type": "feed", "url": "https://www.bleepingcomputer.com/feed/", "language": "en"},
            {"id": "bsi_presse", "type": "feed", "language": "de",
             "url": "https://www.bsi.bund.de/SiteGlobals/Functions/RSSFeed/RSSNewsfeed/RSSNewsfeed_Presse_Veranstaltungen.xml?nn=910128"},
            ABW,
        ],
        "queries": {
            "de": {"extra": ["Wasserwerk Cyberangriff", "Stromnetz Sabotage"],
                   "reports": ["BSI Lagebericht IT-Sicherheit"]},
            "en": {"extra": ["hospital ransomware", "water utility cyberattack"],
                   "reports": ["ENISA threat landscape"]},
        },
        "settings": {"search": {"max_queries_per_run": None, "result_pages_per_query": 5}},
    },
}


def prepare(size):
    folder = PROJECT / "data" / size["folder"]
    config = folder / "config"
    if not config.exists():
        shutil.copytree(PROJECT / "config", config)
        (config / "sources.yaml").write_text(yaml.safe_dump({"sources": size["sources"]}, sort_keys=False),
                                             encoding="utf-8")
        if size["queries"]:
            (config / "queries.yaml").write_text(yaml.safe_dump(size["queries"], allow_unicode=True),
                                                 encoding="utf-8")
        settings = yaml.safe_load((config / "settings.yaml").read_text(encoding="utf-8"))
        for section, values in size["settings"].items():
            settings[section].update(values)
        (config / "settings.yaml").write_text(yaml.safe_dump(settings, sort_keys=False), encoding="utf-8")
    drivers = folder / "data" / "drivers"
    if not drivers.exists() and (PROJECT / "data" / "drivers").exists():
        shutil.copytree(PROJECT / "data" / "drivers", drivers)
    return folder, config


if __name__ == "__main__":
    arguments = sys.argv[1:]
    name = "short"
    if "medium" in arguments:
        name = "medium"
    main_arguments = []
    for argument in arguments:
        if argument not in SIZES:
            main_arguments.append(argument)
    folder, config = prepare(SIZES[name])
    sys.exit(main.main(main_arguments, config_dir=config, project_dir=folder))
