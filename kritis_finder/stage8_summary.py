import logging
from datetime import datetime
from pathlib import Path


def start_log(log_dir, started):
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"run_{started:%Y-%m-%d_%H%M%S}.log"

    logger = logging.getLogger("kritis_finder")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    to_file = logging.FileHandler(log_path, encoding="utf-8")
    to_file.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S"))
    logger.addHandler(to_file)
    to_terminal = logging.StreamHandler()
    to_terminal.setLevel(logging.WARNING)
    to_terminal.setFormatter(logging.Formatter("  %(levelname)s  %(message)s"))
    logger.addHandler(to_terminal)
    return log_path


def progress(number, total, what):
    percent = 100
    if total > 0:
        percent = number * 100 // total
    print(f"\r      {number} / {total} {what} ({percent} %)", end="", flush=True)
    if number == total:
        print()


def format_seconds(seconds):
    seconds = int(round(seconds))
    if seconds == 0:
        return "<1 s"
    if seconds < 60:
        return str(seconds) + " s"
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    if hours == 0:
        return str(minutes) + " min"
    return str(hours) + " h " + str(minutes).zfill(2) + " min"


def describe_counts(counts):
    parts = []
    for name, value in counts.items():
        if name != "folder":
            parts.append(str(value) + " " + name)
    if not parts:
        return "-"
    return ", ".join(parts)


def summary_text(started, mode, stage_results, log_path):
    total = 0
    for label, counts, seconds in stage_results:
        total += seconds
    lines = ["Run " + started.strftime("%Y-%m-%d %H:%M") + " (" + mode + ") finished after "
             + format_seconds(total)]
    for label, counts, seconds in stage_results:
        lines.append(f"  {label:<14} {describe_counts(counts):<55} {format_seconds(seconds):>10}")
        if "folder" in counts:
            lines.append("                 -> " + counts["folder"])
    lines.append("Log: " + str(log_path))
    return "\n".join(lines)


def run(started, mode, stage_results, log_path):
    text = summary_text(started, mode, stage_results, log_path)
    print(text)
    logging.getLogger("kritis_finder").info("summary\n%s", text)
    return text


def now():
    return datetime.now()
