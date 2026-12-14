import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path


@dataclass
class Source:
    id: str
    name: str
    type: str
    url: str
    language: str


@dataclass
class Query:
    text: str
    language: str
    part: str


@dataclass
class Settings:
    languages: list
    timeout_seconds: float
    retries: int
    pause_per_host_seconds: float
    max_file_size_mb: float
    parallel_downloads: int
    mode: str
    result_pages_per_query: int
    max_queries_per_run: int | None
    pause_between_queries_seconds: float
    pause_between_pages_seconds: float
    published_from: date | None
    published_until: date | None
    database: Path
    exports: Path
    logs: Path
    temp: Path
    browser_profile: Path


@dataclass
class Config:
    attended: bool
    settings: Settings
    sources: list[Source]
    queries: list[Query]
    keywords: dict
    keyword_fingerprint: str
    project_dir: Path = Path(".")
    warnings: list[str] = field(default_factory=list)


@dataclass
class Candidate:
    url: str
    origin: str
    language: str
    title: str | None = None
    excerpt: str | None = None
    published: date | None = None
    unresolved: bool = False


@dataclass
class RunState:
    config: Config
    connection: sqlite3.Connection
    run_id: int
    started: datetime
    temp_dir: Path
    candidates: list[Candidate] = field(default_factory=list)
    counts: dict = field(default_factory=dict)
