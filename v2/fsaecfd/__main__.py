"""Command line (run from the v2 folder):

  python -m fsaecfd check <config.json> [...]
  python -m fsaecfd generate <config.json> -o <MacroName>.java [--compile]
"""
import argparse
import glob
import subprocess
import sys
from pathlib import Path

from .config import ConfigError, load_case

STAR_API = Path(__file__).resolve().parent.parent / "tools" / "star_api.py"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m fsaecfd")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="Check config files and list every problem found.")
    check.add_argument("files", nargs="+", help="Config files; wildcards like examples/*.json work on Windows too.")
    gen = sub.add_parser("generate", help="Write a STAR-CCM+ macro for a config.")
    gen.add_argument("config")
    gen.add_argument("-o", "--output", required=True,
                     help="Macro file to write. Its name (without .java) becomes the Java class name.")
    gen.add_argument("--compile", action="store_true",
                     help="Also compile it against the local STAR install (tools/star_api.py).")
    args = parser.parse_args(argv)
    return run_check(args.files) if args.command == "check" else run_generate(args)


def run_check(patterns):
    files = [match for pattern in patterns for match in (sorted(glob.glob(pattern)) or [pattern])]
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


def run_generate(args):
    from .generator import UnsupportedFeature, generate
    output = Path(args.output)
    try:
        case = load_case(args.config)
        text = generate(case, output.stem)
    except ConfigError as error:
        print(f"FAIL {args.config} ({len(error.messages)} problem(s))")
        for message in error.messages:
            print(f"  - {message}")
        return 1
    except (UnsupportedFeature, ValueError) as error:
        print(f"FAIL {error}")
        return 1
    output.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {output} ({text.count(chr(10))} lines)")
    if args.compile:
        return subprocess.run([sys.executable, str(STAR_API), "compile", str(output)]).returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
