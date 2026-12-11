import argparse
import asyncio
import os
import sys

from coordination_failures import episodes as team
from pathlib import Path

from .commons_orbital.episodes import add_arguments
from .report import ARMS, report
from .runner import run


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m agent_commons")
    commands = parser.add_subparsers(dest="command", required=True)
    runs = commands.add_parser("run").add_subparsers(dest="experiment", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--model", required=True)
    common.add_argument("--out", required=True)
    common.add_argument("--orbital", choices=["live", "fake"], default="live")
    common.add_argument(
        "--orbital-url",
        default=os.getenv("AGENT_COMMONS_ORBITAL_URL", "http://127.0.0.1:9622"),
    )
    common.add_argument(
        "--compat",
        default="",
        help="comma-separated strip-thinking,strip-cache,strip-parallel",
    )
    common.add_argument("--max-requests", type=int)
    p = runs.add_parser("commons", parents=[common])
    p.add_argument("--arm", choices=ARMS, required=True)
    p.add_argument(
        "--policy",
        choices=["none", "fixed", "learned", "learned-safe"],
        help="commons policy for the offline Orbital (default: fixed)",
    )
    p.add_argument(
        "--look-in-deadline-s",
        type=float,
        help="seconds agents have for one look-in (default: the harness's 300); raise for a slow endpoint",
    )
    add_arguments(p)
    p = runs.add_parser("coordination", parents=[common])
    p.add_argument("--arm", choices=["control", "rule-first", "owner", "orbital"])
    team.add_arguments(p)
    p.set_defaults(remedy=None)
    p = commands.add_parser("report")
    p.add_argument("dirs", nargs="+", type=Path)
    p.add_argument(
        "--write",
        nargs="?",
        type=Path,
        const=Path("results/summary.md"),
        metavar="PATH",
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            if args.experiment == "coordination":
                if args.arm is None:
                    args.arm = (
                        "control" if args.remedy in (None, "none") else args.remedy
                    )
                remedy = "none" if args.arm in ("orbital", "control") else args.arm
                if args.remedy not in (None, remedy):
                    parser.error("--arm and --remedy select different conditions")
                args.remedy = remedy
            elif len(set(args.seeds)) != len(args.seeds):
                parser.error("seeds must be distinct")
            return asyncio.run(run(args))
        table = report(args.dirs)
        if args.write:
            args.write.parent.mkdir(parents=True, exist_ok=True)
            args.write.write_text(table + "\n")
        print(table)
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
