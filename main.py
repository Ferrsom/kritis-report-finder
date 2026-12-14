import logging
import sys
from pathlib import Path

from kritis_finder import pipeline, stage8_summary
from kritis_finder.stage0_config import ConfigError, load_config

PROJECT_DIR = Path(__file__).resolve().parent
USAGE = "usage: python main.py [--unattended]"
HELP = ("Find published reports about incidents at critical infrastructure.\n"
        "  --unattended   nobody is at the keyboard: skip stage 4, CAPTCHAs make queries pending")


def parse_args(argv):
    unattended = False
    for word in argv:
        if word == "--unattended":
            unattended = True
        elif word == "--help" or word == "-h":
            print(USAGE)
            print(HELP)
            sys.exit(0)
        else:
            print("unknown argument: " + word)
            print(USAGE)
            sys.exit(1)
    return unattended


def has_terminal():
    return sys.stdin is not None and sys.stdin.isatty()


def is_attended(unattended, terminal):
    return not unattended and terminal


def main(argv=None, config_dir=PROJECT_DIR / "config", project_dir=PROJECT_DIR):
    if argv is None:
        argv = sys.argv[1:]
    unattended = parse_args(argv)
    terminal = has_terminal()
    attended = is_attended(unattended, terminal)
    if not unattended and not terminal:
        print("no terminal attached: running unattended")

    try:
        config = load_config(config_dir, project_dir, attended)
    except ConfigError as problem:
        print("Config problems, run stopped (nothing was downloaded):")
        for error in problem.errors:
            print(f"  ERROR  {error}")
        for warning in problem.warnings:
            print(f"  WARN   {warning}")
        return 1

    started = stage8_summary.now()
    log_path = stage8_summary.start_log(config.settings.logs, started)
    try:
        pipeline.run(config, started, log_path)
    except Exception:
        logging.getLogger("kritis_finder").exception("run stopped by a fatal error")
        print(f"Run stopped by a fatal error, see {log_path}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
