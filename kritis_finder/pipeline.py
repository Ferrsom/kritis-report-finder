import logging
import shutil
import time
from dataclasses import asdict

from kritis_finder import (db, stage1a_sources, stage1b_search, stage2_register, stage3_download,
                           stage4_blocked, stage5_extract, stage6_assess, stage7_export,
                           stage8_summary)
from kritis_finder.models import RunState

log = logging.getLogger("kritis_finder")

STAGES = [
    ("1a sources", stage1a_sources),
    ("1b search", stage1b_search),
    ("2  register", stage2_register),
    ("3  download", stage3_download),
    ("4  blocked", stage4_blocked),
    ("5  extract", stage5_extract),
    ("6  assess", stage6_assess),
    ("7  export", stage7_export),
]


def run(config, started, log_path):
    mode = "unattended"
    if config.attended:
        mode = "attended"
    connection = db.connect(config.settings.database)
    try:
        run_id = db.start_run(connection, mode, config.keyword_fingerprint, asdict(config.settings))
        state = RunState(config=config, connection=connection, run_id=run_id, started=started,
                         temp_dir=config.settings.temp / f"run_{run_id}")
        log.info("run %s started (%s), %d sources, %d queries", run_id, mode,
                 len(config.sources), len(config.queries))
        for warning in config.warnings:
            log.warning(warning)

        stage_results = []
        number = 0
        for label, stage in STAGES:
            number += 1
            position = "[" + str(number) + "/" + str(len(STAGES)) + "]"
            if stage is stage4_blocked and not config.attended:
                log.info("%s skipped (unattended, D25)", label)
                print(f"{position} {label}  skipped (unattended)", flush=True)
                stage_results.append((label, {"skipped": "unattended"}, 0.0))
                continue
            log.info("%s started", label)
            print(f"{position} {label}", flush=True)
            stage_started = time.time()
            counts = stage.run(state)
            stage_results.append((label, counts, time.time() - stage_started))

        shutil.rmtree(config.settings.temp, ignore_errors=True)
        per_stage = {}
        for label, counts, seconds in stage_results:
            per_stage[label] = {"counts": counts, "seconds": round(seconds, 1)}
        db.finish_run(connection, run_id, per_stage)
        return stage8_summary.run(started, mode, stage_results, log_path)
    finally:
        connection.close()
