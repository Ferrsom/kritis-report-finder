import json
import logging
import os
import shutil
from pathlib import Path
from urllib.parse import urlsplit

from kritis_finder import db

log = logging.getLogger("kritis_finder")


def run_folder(exports_dir, started):
    name = "run_" + started.strftime("%Y-%m-%d_%H%M%S")
    folder = Path(exports_dir) / name
    number = 2
    while folder.exists():
        folder = Path(exports_dir) / (name + "_" + str(number))
        number += 1
    (folder / "files").mkdir(parents=True)
    return folder


def website(url):
    host = urlsplit(url).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def text_or_empty(value):
    if value is None:
        return ""
    return value


def text_file_content(row, source, date_found, text):
    published = row["published"]
    if published is None:
        published = "unknown"
    return ("Title: " + text_or_empty(row["title"]) + "\n"
            + "URL: " + row["url"] + "\n"
            + "Source: " + text_or_empty(source) + "\n"
            + "Published: " + published + "\n"
            + "Found: " + date_found + "\n\n"
            + text + "\n")


def configured_source(origins):
    for origin in origins:
        if origin.startswith("source:"):
            return origin[len("source:"):]
    return None


def all_sectors(passages):
    sectors = []
    for passage in passages:
        for sector in passage["sectors"]:
            if sector not in sectors:
                sectors.append(sector)
    return sorted(sectors)


def copy_files(row, number, folder, source, date_found):
    original = Path(row["file_path"])
    file_name = str(number).zfill(3) + "_" + website(row["url"])
    local_file = "files/" + file_name + original.suffix
    shutil.copyfile(original, folder / local_file)
    text_file = None
    if original.suffix == ".html":
        pages = json.loads(Path(row["text_path"]).read_text(encoding="utf-8"))
        text_file = "files/" + file_name + ".txt"
        content = text_file_content(row, source, date_found, "\n".join(pages))
        (folder / text_file).write_text(content, encoding="utf-8")
    return local_file, text_file


def write_finding(row, number, folder, run_name, date_found, connection):
    origins = db.origins_of(connection, row["id"])
    source = configured_source(origins)
    found_via = []
    same_text_at = []
    for origin in origins:
        if origin.startswith("same_text:"):
            same_text_at.append(origin[len("same_text:"):])
        else:
            found_via.append(origin)
    local_file, text_file = copy_files(row, number, folder, source, date_found)

    published_from = row["published_from"]
    if published_from is None:
        published_from = "unknown"
    passages = json.loads(row["evidence"])
    return {
        "finding_id": run_name + "-" + str(number).zfill(3),
        "title": row["title"],
        "url": row["url"],
        "source": source,
        "found_via": found_via,
        "same_text_at": same_text_at,
        "language": row["language"],
        "published": row["published"],
        "published_from": published_from,
        "date_found": date_found,
        "sectors": all_sectors(passages),
        "passages": passages,
        "local_file": local_file,
        "text_file": text_file,
    }


def not_retrieved(connection, run_id):
    rows = connection.execute(
        "SELECT * FROM documents WHERE status = 'pending' OR (status = 'failed' AND failed_in_run = ?) "
        "ORDER BY id", (run_id,)).fetchall()
    entries = []
    for row in rows:
        entries.append({
            "url": row["url"],
            "found_via": db.origins_of(connection, row["id"]),
            "title": row["title"],
            "excerpt": row["excerpt"],
            "reason": row["reason"],
            "tries": row["retries"],
        })
    return entries


def write_json_safely(path, data):
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def new_relevant_documents(connection):
    return connection.execute(
        "SELECT * FROM documents WHERE status = 'relevant' AND reported_in_run IS NULL AND same_as IS NULL "
        "ORDER BY id").fetchall()


def run_summary(state, findings, missing):
    run_info = state.connection.execute("SELECT started, mode FROM runs WHERE id = ?",
                                        (state.run_id,)).fetchone()
    return {
        "started": run_info["started"],
        "finished": db.now(),
        "mode": run_info["mode"],
        "counts": {
            "found": state.counts.get("found", 0),
            "downloaded": state.counts.get("downloaded", 0),
            "relevant": state.counts.get("relevant", 0),
            "new_findings": len(findings),
            "not_retrieved": len(missing),
        },
    }


def run(state):
    folder = run_folder(state.config.settings.exports, state.started)
    date_found = state.started.date().isoformat()
    rows = new_relevant_documents(state.connection)
    findings = []
    exported_rows = []
    for row in rows:
        number = len(findings) + 1
        try:
            finding = write_finding(row, number, folder, folder.name, date_found, state.connection)
        except Exception as error:
            log.warning("07 export %s: could not copy the files (%s)", row["url"], error)
            db.mark_failed(state.connection, row["id"], "export_failed", state.run_id)
            continue
        findings.append(finding)
        exported_rows.append(row)
    missing = not_retrieved(state.connection, state.run_id)
    data = {"run": run_summary(state, findings, missing), "findings": findings, "not_retrieved": missing}
    write_json_safely(folder / "findings.json", data)

    for row in exported_rows:
        db.mark_reported(state.connection, row["id"], state.run_id)
    state.connection.execute("UPDATE documents SET status = 'reported' "
                             "WHERE status = 'relevant' AND reported_in_run IS NOT NULL")
    state.connection.commit()
    log.info("07 export %d new findings, %d not retrieved -> %s", len(findings), len(missing), folder)
    return {"new findings": len(findings), "not retrieved": len(missing), "folder": str(folder)}
