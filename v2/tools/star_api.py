#!/usr/bin/env python3
"""Search and read the STAR-CCM+ Java API docs, and compile macros against STAR's jars.

Uses only the Python standard library. Reads the Javadoc and jars from a local
STAR-CCM+ install at runtime; nothing from the install is copied or stored.
Compiling never runs the macro and needs no STAR licence.

  python star_api.py search PartImportManager
  python star_api.py search PartImportManager.importCad
  python star_api.py doc star.meshing.PartImportManager
  python star_api.py compile MyMacro.java

Install discovery (first match wins):
  STAR:  --star PATH, $STARCCM_HOME, then standard Siemens install folders (newest version).
  JDK:   --jdk PATH, $STARCCM_JDK, $JAVA_HOME, javac on PATH, then standard JDK folders.
         The JDK must be at least as new as the Java version STAR's jars were built for.
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from html.parser import HTMLParser
from pathlib import Path

STAR_SEARCH_GLOBS = [
    r"C:\Program Files\Siemens\*\STAR-CCM+*",
    "/opt/Siemens/*/STAR-CCM+*",
    "/opt/CD-adapco/*/STAR-CCM+*",
    str(Path.home() / "Siemens" / "*" / "STAR-CCM+*"),
]
JDK_SEARCH_GLOBS = [
    r"C:\Program Files\Eclipse Adoptium\jdk-*",
    r"C:\Program Files\Java\jdk-*",
    r"C:\Program Files\Microsoft\jdk-*",
    "/usr/lib/jvm/*",
    "/opt/java/*",
]
EXE = ".exe" if os.name == "nt" else ""


def fail(message):
    print("error: " + message, file=sys.stderr)
    sys.exit(2)


def version_key(path):
    return [int(n) for n in re.findall(r"\d+", Path(path).name)]


# ---------------------------------------------------------------- STAR install
def find_star(explicit):
    for candidate in [explicit, os.environ.get("STARCCM_HOME")]:
        if candidate:
            path = Path(candidate)
            if not (path / "star").is_dir():
                fail(f"{path} is not a STAR-CCM+ install folder (expected a 'star' subfolder).")
            return path
    found = [p for pattern in STAR_SEARCH_GLOBS for p in glob.glob(pattern) if Path(p, "star").is_dir()]
    if not found:
        fail("No STAR-CCM+ install found. Pass --star or set STARCCM_HOME.")
    return Path(max(found, key=version_key))


def javadoc_root(star):
    root = star / "doc" / "client" / "html"
    if not (root / "type-search-index.js").is_file():
        fail(f"No Javadoc search index under {root}.")
    return root


def star_jars(star):
    jars = sorted((star / "star" / "lib" / "java").rglob("*.jar"))
    if not jars:
        fail(f"No jars under {star / 'star' / 'lib' / 'java'}.")
    return jars


def required_java(jars):
    """Java feature version STAR's own classes were compiled for (class file major - 44)."""
    for jar in jars:
        if jar.name != "starbase.jar":
            continue
        with zipfile.ZipFile(jar) as z:
            header = z.read("star/common/StarMacro.class")[:8]
        return int.from_bytes(header[6:8], "big") - 44
    return None


# ---------------------------------------------------------------- JDK
def javac_version(javac):
    try:
        out = subprocess.run([str(javac), "-version"], capture_output=True, text=True, timeout=60)
    except OSError:
        return None
    match = re.search(r"javac (\d+)", out.stdout + out.stderr)
    return int(match.group(1)) if match else None


def find_javac(explicit, minimum):
    candidates = []
    for home in [explicit, os.environ.get("STARCCM_JDK"), os.environ.get("JAVA_HOME")]:
        if home:
            candidates.append(Path(home) / "bin" / ("javac" + EXE))
    on_path = shutil.which("javac")
    if on_path:
        candidates.append(Path(on_path))
    for pattern in JDK_SEARCH_GLOBS:
        for home in sorted(glob.glob(pattern), key=version_key, reverse=True):
            candidates.append(Path(home) / "bin" / ("javac" + EXE))
    seen = []
    for javac in candidates:
        if not javac.is_file() or javac in seen:
            continue
        seen.append(javac)
        version = javac_version(javac)
        if version and (minimum is None or version >= minimum):
            return javac, version
    need = f"Java {minimum}+" if minimum else "a JDK"
    fail(f"No suitable javac found; STAR's jars need {need}. Pass --jdk or set STARCCM_JDK.")


# ---------------------------------------------------------------- search
def load_index(root, name):
    text = (root / name).read_text(encoding="utf-8")
    start, end = text.find("["), text.rfind("]")
    return json.loads(text[start:end + 1])


def class_url(package, name):
    return package.replace(".", "/") + "/" + name + ".html"


def search(root, query, kind, limit):
    if "." in query and query[0].isupper():
        cls, _, member = query.partition(".")
    else:
        cls, member = None, None
    q = query.lower()
    hits = []
    if kind in ("type", "all") and cls is None:
        for t in load_index(root, "type-search-index.js"):
            if "p" in t and q in t["l"].lower():
                hits.append((0 if t["l"].lower() == q else 1, f"[type]   {t['p']}.{t['l']}"))
    if kind in ("member", "all"):
        for m in load_index(root, "member-search-index.js"):
            if "c" not in m:
                continue
            if cls is not None:
                ok = m["c"].lower() == cls.lower() and m["l"].lower().startswith(member.lower())
            else:
                ok = q in m["l"].lower()
            if ok:
                hits.append((2, f"[member] {m['p']}.{m['c']}.{m['l']}"))
    hits.sort()
    for _, line in hits[:limit]:
        print(line)
    more = len(hits) - limit
    print(f"-- {min(len(hits), limit)} of {len(hits)} matches" + (f" (use --limit to see {more} more)" if more > 0 else ""))
    if cls is not None:
        print("-- note: members inherited from superclasses are not listed; use `doc` on the class to see them.")


# ---------------------------------------------------------------- doc
class _Text(HTMLParser):
    """Collects the text of <main>, keeping line breaks at block elements."""
    BLOCK = {"p", "div", "section", "li", "tr", "h1", "h2", "h3", "h4", "h5", "dt", "dd", "pre", "br", "table"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.depth, self.skip = [], 0, 0

    def handle_starttag(self, tag, attrs):
        if tag == "main":
            self.depth += 1
        elif tag in ("script", "style"):
            self.skip += 1
        elif self.depth and tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "main":
            self.depth -= 1
        elif tag in ("script", "style"):
            self.skip -= 1

    def handle_data(self, data):
        if self.depth and not self.skip:
            self.parts.append(data)


def resolve_doc(root, name):
    if name.endswith(".html"):
        path = (root / name).resolve()
    else:
        matches = [t for t in load_index(root, "type-search-index.js")
                   if "p" in t and (f"{t['p']}.{t['l']}" == name or t["l"] == name)]
        if not matches:
            fail(f"No class named {name}. Try: search {name}")
        if len(matches) > 1:
            fail("Ambiguous; use the full name: " + ", ".join(f"{t['p']}.{t['l']}" for t in matches))
        path = (root / class_url(matches[0]["p"], matches[0]["l"])).resolve()
    if root.resolve() not in path.parents or not path.is_file():
        fail(f"{name} is not a page in the Javadoc.")
    return path


def doc(root, name, offset, max_chars):
    parser = _Text()
    parser.feed(resolve_doc(root, name).read_text(encoding="utf-8"))
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    chunk = text[offset:offset + max_chars]
    print(chunk)
    if offset + max_chars < len(text):
        print(f"\n-- truncated; continue with --offset {offset + max_chars} ({len(text)} characters total)")


# ---------------------------------------------------------------- compile
def compile_macros(star, jdk, files, max_errors):
    sources = [Path(f).resolve() for f in files]
    for source in sources:
        if not source.is_file() or source.suffix != ".java":
            fail(f"{source} is not a .java file.")
    jars = star_jars(star)
    javac, version = find_javac(jdk, required_java(jars))
    print(f"-- STAR {star.name} | javac {version} ({javac})")
    with tempfile.TemporaryDirectory(prefix="star_api_") as work:
        classpath = os.pathsep.join(j.as_posix() for j in jars)
        argfile = Path(work, "args.txt")
        argfile.write_text(f'-cp "{classpath}"\n', encoding="utf-8")
        cmd = [str(javac), "-proc:none", "-nowarn", f"-Xmaxerrs", str(max_errors),
               "-d", str(Path(work, "classes")), "@" + str(argfile), *map(str, sources)]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    output = (result.stdout + result.stderr).strip()
    if output:
        print(output)
    print("-- compile " + ("OK" if result.returncode == 0 else f"FAILED (exit {result.returncode})"))
    return result.returncode


# ---------------------------------------------------------------- CLI
def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--star", help="STAR-CCM+ install folder (the one containing 'star' and 'doc').")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("search", help="Find classes and methods. 'Class.method' searches one class's own members.")
    p.add_argument("query")
    p.add_argument("--kind", choices=["type", "member", "all"], default="all")
    p.add_argument("--limit", type=int, default=25)

    p = sub.add_parser("doc", help="Print a class's documentation as text.")
    p.add_argument("name", help="Class name (PartImportManager), full name (star.meshing.PartImportManager) or .html path.")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--max-chars", type=int, default=20000)

    p = sub.add_parser("compile", help="Compile macros against STAR's jars (nothing is run).")
    p.add_argument("files", nargs="+")
    p.add_argument("--jdk", help="JDK folder (the one containing bin/javac).")
    p.add_argument("--max-errors", type=int, default=100)

    p = sub.add_parser("info", help="Show which STAR install and JDK would be used.")
    p.add_argument("--jdk")

    args = parser.parse_args()
    star = find_star(args.star)
    if args.command == "search":
        search(javadoc_root(star), args.query, args.kind, args.limit)
    elif args.command == "doc":
        doc(javadoc_root(star), args.name, args.offset, args.max_chars)
    elif args.command == "compile":
        sys.exit(compile_macros(star, args.jdk, args.files, args.max_errors))
    elif args.command == "info":
        jars = star_jars(star)
        need = required_java(jars)
        javac, version = find_javac(args.jdk, need)
        print(f"STAR:    {star}\nJavadoc: {star / 'doc' / 'client' / 'html'}\n"
              f"Jars:    {len(jars)} (built for Java {need})\nJavac:   {javac} (Java {version})")


if __name__ == "__main__":
    main()
