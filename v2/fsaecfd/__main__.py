"""Command line (run from the v2 folder):

  python -m fsaecfd check <config.json> [...]
  python -m fsaecfd generate <config.json> -o <MacroName>.java [--compile]
  python -m fsaecfd measure <config.json> --step <car.step> [--dry-run]
"""
import argparse
import glob
import json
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
    meas = sub.add_parser("measure", help="Measure the config's parts in a STEP file (OpenCascade) and store the "
                                          "results in the config's geometry.measurements.")
    meas.add_argument("config")
    meas.add_argument("--step", required=True, help="STEP file the simulation's CAD was (or will be) imported from.")
    meas.add_argument("--dry-run", action="store_true", help="Print the measurements without changing the config.")
    args = parser.parse_args(argv)
    if args.command == "check":
        return run_check(args.files)
    return run_generate(args) if args.command == "generate" else run_measure(args)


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


def run_measure(args):
    try:
        from .measure import step
    except ImportError as error:
        print(f"FAIL {error}")
        return 1
    from datetime import datetime, timezone

    from . import jsonfmt
    from .config import load_case_text
    from .generator import GENERATOR_VERSION

    path = Path(args.config)
    try:
        case = load_case(path)
        parts, skipped = step.measure_case(case, args.step)
    except ConfigError as error:
        print(f"FAIL {args.config} ({len(error.messages)} problem(s))")
        for message in error.messages:
            print(f"  - {message}")
        return 1
    except step.MeasureError as error:
        print(f"FAIL measuring {Path(args.step).name}")
        for message in error.messages:
            print(f"  - {message}")
        return 1

    raw = json.loads(path.read_text(encoding="utf-8-sig"))   # keep the user's own keys; defaults stay implicit
    raw["geometry"]["measurements"] = {
        "tool": "fsaecfd-occ",
        "tool_version": f"fsaecfd {GENERATOR_VERSION}, OCP {step.OCP_VERSION}",
        "step_sha256": step.file_sha256(args.step),
        "measured_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "parts": parts,
    }
    text = jsonfmt.dumps(raw)
    _print_measurements(case, parts, skipped, Path(args.step).name)
    try:
        load_case_text(text, source=str(path))
    except ConfigError as error:
        print(f"FAIL the measured config would not pass the checks ({len(error.messages)} problem(s)); "
              "nothing was written:")
        for message in error.messages:
            print(f"  - {message}")
        return 1
    if args.dry_run:
        print("Dry run: config not changed.")
        return 0
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote geometry.measurements to {path}")
    return 0


def _print_measurements(case, parts, skipped, step_name):
    print(f"Measured {len(parts)} part(s) in {step_name} (metres):")
    print(f"  {'part':<14} {'size x':>8} {'size y':>8} {'size z':>8}   lowest z   axle / radius")
    for part in case.parts:
        if part.id not in parts:
            continue
        (x0, y0, z0), (x1, y1, z1) = parts[part.id]["bounds_m"]
        axle = parts[part.id].get("axle")
        wheel = ""
        if axle:
            o, d = axle["origin_m"], axle["direction"]
            wheel = (f"centre ({o[0]:.4f}, {o[1]:.4f}, {o[2]:.4f}) dir ({d[0]:.3f}, {d[1]:.3f}, {d[2]:.3f}) "
                     f"r {axle['radius_m']:.4f}")
        print(f"  {part.star_name:<14} {x1 - x0:8.4f} {y1 - y0:8.4f} {z1 - z0:8.4f}   {z0:8.4f}   {wheel}")
    boxes = [p["bounds_m"] for p in parts.values()]
    lo = [min(b[0][k] for b in boxes) for k in range(3)]
    hi = [max(b[1][k] for b in boxes) for k in range(3)]
    print(f"  whole car: ({lo[0]:.4f}, {lo[1]:.4f}, {lo[2]:.4f}) to ({hi[0]:.4f}, {hi[1]:.4f}, {hi[2]:.4f})")
    if skipped:
        print("  optional parts not in the STEP file (skipped): " + ", ".join(skipped))


if __name__ == "__main__":
    sys.exit(main())
