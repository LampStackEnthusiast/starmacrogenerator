"""Command line: python -m fsaecfd check <config.json> [...]  (run from the v2 folder)."""
import argparse
import glob
import sys

from .config import ConfigError, load_case


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m fsaecfd")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="Check config files and list every problem found.")
    check.add_argument("files", nargs="+", help="Config files; wildcards like examples/*.json work on Windows too.")
    args = parser.parse_args(argv)

    files = [match for pattern in args.files for match in (sorted(glob.glob(pattern)) or [pattern])]
    failed = 0
    for path in files:
        try:
            case = load_case(path)
        except ConfigError as error:
            failed += 1
            print(f"FAIL {path} ({len(error.messages)} problem(s))")
            for message in error.messages:
                print(f"  - {message}")
        else:
            print(f"OK   {path} ({case.kind}, {len(case.parts)} part(s), sha256 {case.sha256[:12]})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
