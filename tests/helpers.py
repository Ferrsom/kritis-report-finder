import shutil
from datetime import datetime
from pathlib import Path

import yaml

from kritis_finder import db
from kritis_finder.models import RunState
from kritis_finder.stage0_config import load_config

PROJECT_DIR = Path(__file__).resolve().parent.parent


def make_config(tmp_path, sources=None, attended=False, settings=None):
    folder = tmp_path / "config"
    if not folder.exists():
        shutil.copytree(PROJECT_DIR / "config", folder)
    if sources is not None:
        (folder / "sources.yaml").write_text(yaml.safe_dump({"sources": sources}), encoding="utf-8")
    data = yaml.safe_load((folder / "settings.yaml").read_text(encoding="utf-8"))
    data["network"]["pause_per_host_seconds"] = 0.01
    data["network"]["retries"] = 1
    if settings is not None:
        for section, values in settings.items():
            data[section].update(values)
    (folder / "settings.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    return load_config(folder, tmp_path, attended=attended)


def make_state(config, connection=None):
    if connection is None:
        connection = db.connect(config.settings.database)
    mode = "unattended"
    if config.attended:
        mode = "attended"
    run_id = db.start_run(connection, mode, config.keyword_fingerprint, {})
    return RunState(config=config, connection=connection, run_id=run_id, started=datetime.now(),
                    temp_dir=config.settings.temp / f"run_{run_id}")


def status_of(connection, url):
    row = connection.execute("SELECT status, reason FROM documents WHERE url = ?", (url,)).fetchone()
    if row is None:
        return None
    return (row["status"], row["reason"])
