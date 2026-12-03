#!/usr/bin/env python3
"""Compare two setup summaries written by DumpSetup.java (e.g. a V1 macro's result against V2's).

  python compare_setups.py v1_setup.txt v2_setup.txt [--map OLD=NEW ...] [--tol 1e-9]

Object names in the first file are renamed with the built-in V1 -> V2 table (plus any --map) before
comparing. Lines are matched by everything left of " = "; numbers within the relative tolerance count
as equal. Exit code 0 when the setups match (cell counts are reported separately).
"""
import argparse
import re
import sys

V1_TO_V2 = [  # longest names first so prefixes don't clash
    ("LHC_Car_Surface_Control", "CFD_car"),
    ("LHC_Downforce_Half", "CFD_downforce_half"),
    ("LHC_Half_Car_Forces", "CFD_Forces"),
    ("LHC_Refinement_Bounds", "CFD_Refinement_Bounds"),
    ("LHC_Reference_Bounds", "CFD_Reference_Bounds"),
    ("LHC_Automated_Mesh", "CFD_Automated_Mesh"),
    ("LHC_Drag_Half", "CFD_drag_half"),
    ("LHC_Subtract", "CFD_Subtract"),
    ("LHC_Domain", "CFD_Domain"),
    ("LHC_Fluid", "CFD_Fluid"),
    ("LHC_Air", "CFD_Air"),
]
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def load(path, renames):
    lines = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            for old, new in renames:
                line = line.replace(old, new)
            lines.append(line)
    return lines


def split(line):
    key, sep, value = line.partition(" = ")
    return (key, value) if sep else (line, None)


def numbers_close(a, b, tol):
    na, nb = NUMBER.findall(a), NUMBER.findall(b)
    if len(na) != len(nb) or NUMBER.sub("#", a) != NUMBER.sub("#", b):
        return False
    return all(abs(float(x) - float(y)) <= tol * max(1.0, abs(float(x)), abs(float(y))) for x, y in zip(na, nb))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("first")
    parser.add_argument("second")
    parser.add_argument("--map", action="append", default=[], metavar="OLD=NEW", help="Extra rename for the first file.")
    parser.add_argument("--tol", type=float, default=1e-9, help="Relative tolerance for numbers (default 1e-9).")
    args = parser.parse_args()
    extra = [tuple(m.split("=", 1)) for m in args.map]
    first = load(args.first, extra + V1_TO_V2)
    second = load(args.second, [])

    cells = {}
    for label, lines in (("first", first), ("second", second)):
        for line in lines:
            if line.startswith("cells "):
                cells[label] = line[6:]
    first = [l for l in first if not l.startswith("cells ")]
    second = [l for l in second if not l.startswith("cells ")]

    a = {}
    for line in first:
        a.setdefault(split(line)[0], []).append(split(line)[1])
    b = {}
    for line in second:
        b.setdefault(split(line)[0], []).append(split(line)[1])

    only_a = sorted(k for k in a if k not in b)
    only_b = sorted(k for k in b if k not in a)
    changed = []
    for key in sorted(set(a) & set(b)):
        va, vb = a[key], b[key]
        if va == vb:
            continue
        if len(va) == len(vb) and all(x is not None and y is not None and numbers_close(x, y, args.tol)
                                      for x, y in zip(va, vb)):
            continue
        changed.append((key, va, vb))

    for title, keys in (("Only in " + args.first, only_a), ("Only in " + args.second, only_b)):
        if keys:
            print(f"--- {title} ({len(keys)})")
            for k in keys:
                values = a.get(k) or b.get(k)
                print(f"  {k}" + (f" = {values[0]}" if values[0] is not None else ""))
    if changed:
        print(f"--- Different values ({len(changed)})")
        for key, va, vb in changed:
            print(f"  {key}\n      first:  {va}\n      second: {vb}")
    if cells:
        print(f"--- Cells: first {cells.get('first', '?')}, second {cells.get('second', '?')}")
        try:
            c1, c2 = int(cells["first"]), int(cells["second"])
            print(f"    difference {c2 - c1:+d} ({(c2 - c1) / c1:+.3%})")
        except (KeyError, ValueError, ZeroDivisionError):
            pass
    same = not (only_a or only_b or changed)
    print("MATCH" if same else f"DIFFERENT: {len(only_a)} only-first, {len(only_b)} only-second, {len(changed)} changed")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
