import shutil
import sqlite3
from pathlib import Path

import pytest

import main

PROJECT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def config_dir(tmp_path):
    folder = tmp_path / "config"
    shutil.copytree(PROJECT_DIR / "config", folder)
    (folder / "sources.yaml").write_text("sources: []\n", encoding="utf-8")
    return folder


def test_flag_typo_stops_with_exit_code_1(capsys):
    with pytest.raises(SystemExit) as stop:
        main.parse_args(["--unatended"])
    assert stop.value.code == 1
    assert "unknown argument: --unatended" in capsys.readouterr().out


def test_help_shows_the_usage_and_stops(capsys):
    with pytest.raises(SystemExit) as stop:
        main.parse_args(["--help"])
    assert stop.value.code == 0
    assert "usage: python main.py [--unattended]" in capsys.readouterr().out


def test_unattended_flag():
    assert main.is_attended(main.parse_args(["--unattended"]), terminal=True) is False
    assert main.is_attended(main.parse_args([]), terminal=True) is True


def test_no_terminal_means_unattended():
    assert main.is_attended(main.parse_args([]), terminal=False) is False


def test_config_error_gives_exit_code_1(config_dir, tmp_path, capsys):
    (config_dir / "settings.yaml").write_text("network:\n  timout_seconds: 10\n", encoding="utf-8")
    assert main.main(["--unattended"], config_dir=config_dir, project_dir=tmp_path) == 1
    out = capsys.readouterr().out
    assert "Config problems, run stopped" in out
    assert "unknown setting 'network.timout_seconds' (typo?)" in out
    assert not (tmp_path / "data").exists()


def test_empty_run_goes_through_all_stages(config_dir, tmp_path, capsys):
    assert main.main(["--unattended"], config_dir=config_dir, project_dir=tmp_path) == 0
    out = capsys.readouterr().out
    for label in ("1a sources", "1b search", "2  register", "3  download", "4  blocked",
                  "5  extract", "6  assess", "7  export"):
        assert label in out
    assert "skipped" in out

    connection = sqlite3.connect(tmp_path / "data" / "findings.db")
    tables = set()
    for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
        tables.add(row[0])
    assert tables == {"runs", "search_queries", "documents", "origins"}
    mode, finished = connection.execute("SELECT mode, finished FROM runs").fetchone()
    assert mode == "unattended" and finished
    connection.close()
    assert len(list((tmp_path / "data" / "logs").glob("run_*.log"))) == 1


def test_fatal_error_gives_exit_code_2(config_dir, tmp_path, monkeypatch):
    def broken_stage(state):
        raise RuntimeError("database broken")
    monkeypatch.setattr(main.pipeline.stage2_register, "run", broken_stage)
    assert main.main(["--unattended"], config_dir=config_dir, project_dir=tmp_path) == 2
