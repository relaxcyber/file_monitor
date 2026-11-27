"""Command line interface (argparse): init, check, update, watch.

Owner: Donald. Branch: feature/cli
Should be written last because it uses every other module.
"""

import argparse
import sys
from pathlib import Path

from fim import config, logger, monitor, report
from fim.baseline import BaselineError, load_baseline, save_baseline
from fim.comparer import compare
from fim.scanner import scan

EXIT_OK = 0
EXIT_CHANGES = 1
EXIT_ERROR = 2


def positive_float(text):
    """argparse type for --interval, zero would make a busy loop."""
    value = float(text)
    if not value > 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return value


def build_parser():
    """Describe all commands and their options."""
    # options that every command has
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("folder", help="folder to monitor")
    common.add_argument("--baseline", default="baseline.json",
                        help="baseline file (default: %(default)s)")
    common.add_argument("--ignore", action="append", default=[], metavar="PATTERN",
                        help="skip matching files, can be used many times")
    common.add_argument("--config", default="fim.json",
                        help="optional config file (default: %(default)s)")
    common.add_argument("--log-file", default="fim.log",
                        help="log file (default: %(default)s)")
    common.add_argument("-v", "--verbose", action="store_true",
                        help="show debug messages")

    # options for commands that print changes
    output = argparse.ArgumentParser(add_help=False)
    output.add_argument("--format", choices=["text", "json", "csv"], default="text")

    parser = argparse.ArgumentParser(prog="fim", description="File integrity monitor")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", parents=[common], help="create a baseline")
    sub.add_parser("check", parents=[common, output],
                   help="compare the folder with the baseline")
    sub.add_parser("update", parents=[common, output],
                   help="accept the current state as the new baseline")
    watch = sub.add_parser("watch", parents=[common, output],
                           help="check again every N seconds")
    watch.add_argument("--interval", type=positive_float, default=10,
                       help="seconds between checks (default: %(default)s)")
    return parser


def take_snapshot(args):
    """Scan the folder with all ignore rules applied."""
    settings = config.load_config(args.config)
    patterns = list(settings.get("ignore", config.DEFAULT_IGNORE)) + args.ignore

    # our own files can be inside the monitored folder, they change on every
    # run, so we must not report them
    own_files = _inside(args.folder, [args.baseline, args.log_file])

    def ignore(rel):
        return rel in own_files or config.is_ignored(rel, patterns)

    return scan(args.folder, ignore=ignore)


def _inside(folder, paths):
    """Return those paths that are inside folder, relative to it."""
    root = Path(folder).resolve()
    found = set()
    for path in paths:
        try:
            found.add(Path(path).resolve().relative_to(root).as_posix())
        except ValueError:
            pass  # it is somewhere else, the scan will not see it anyway
    return found


def cmd_init(args):
    """Save the current state as the new baseline."""
    records = take_snapshot(args)
    save_baseline(records, args.baseline)
    print(f"baseline saved: {len(records)} file(s) -> {args.baseline}")
    return EXIT_OK


def cmd_check(args):
    """Print what changed since the baseline."""
    # load first, a missing baseline should fail before a long scan
    old = load_baseline(args.baseline)
    changes = compare(old, take_snapshot(args))
    print(report.render(changes, args.format))
    return EXIT_CHANGES if changes else EXIT_OK


def cmd_update(args):
    """Accept the current state: show the changes and save a new baseline."""
    # update needs an existing baseline, for the first one there is init
    old = load_baseline(args.baseline)
    records = take_snapshot(args)
    changes = compare(old, records)
    if changes:
        print(report.render(changes, args.format))
    save_baseline(records, args.baseline)
    # stderr keeps stdout clean for json and csv output
    print(f"baseline updated: {len(records)} file(s)", file=sys.stderr)
    return EXIT_OK


def cmd_watch(args):
    """Repeat the check until the user presses Ctrl+C."""
    # fail right away if there is no baseline, not after the first interval
    load_baseline(args.baseline)

    def check_once():
        # the baseline is read every time, so "update" from another terminal
        # works without restarting watch
        return compare(load_baseline(args.baseline), take_snapshot(args))

    def on_change(changes):
        # flush so the output shows up immediately, also through a pipe
        print(report.render(changes, args.format), flush=True)

    monitor.watch(check_once, args.interval, on_change)
    return EXIT_OK


COMMANDS = {
    "init": cmd_init,
    "check": cmd_check,
    "update": cmd_update,
    "watch": cmd_watch,
}


def main(argv=None):
    """Run one command and return the exit code."""
    args = build_parser().parse_args(argv)
    try:
        logger.setup_logger(args.log_file, args.verbose)
        return COMMANDS[args.command](args)
    except (BaselineError, OSError, ValueError) as err:
        # expected problems get one readable line instead of a traceback
        print(f"error: {err}", file=sys.stderr)
        return EXIT_ERROR
