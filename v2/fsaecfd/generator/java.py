"""Small helpers for writing Java source."""
import json
import re

JAVA_RESERVED = set("""abstract assert boolean break byte case catch char class const continue default do double
else enum extends final finally float for goto if implements import instanceof int interface long native new package
private protected public return short static strictfp super switch synchronized this throw throws transient try void
volatile while true false null _ var yield record sealed permits""".split())


def class_name(value):
    """Java class name from a filename (optional .java). Same rules as the V1 generators."""
    name = re.sub(r"\.java$", "", value.strip(), flags=re.I)
    if (not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name) or name in JAVA_RESERVED
            or re.fullmatch(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", name, flags=re.I)):
        raise ValueError("Use a Java class name for the macro file: start with a letter, then letters, digits or "
                         "underscores; optional .java extension; no spaces, paths or reserved names.")
    return name


def jstr(value):
    """Java string literal. Non-ASCII is written as \\uXXXX so the file is plain ASCII."""
    return re.sub(r"[\u007f-￿]", lambda m: "\\u%04x" % ord(m.group()), json.dumps(value))


def jnum(value):
    """Java double literal that keeps full precision (always has '.' or an exponent)."""
    text = repr(float(value))
    if text in ("inf", "-inf", "nan"):
        raise ValueError(f"not a finite number: {value}")
    return text if re.search(r"[.eE]", text) else text + ".0"


def jvec(values):
    return "{" + ", ".join(jnum(v) for v in values) + "}"


class Body:
    """Lines of a Java method body. traced() wraps a statement in START/DONE logging."""

    def __init__(self, indent=4):
        self.lines = []
        self.indent = indent

    def raw(self, *lines):
        for line in lines:
            self.lines.append(" " * self.indent + line if line else "")

    def traced(self, statement):
        label = re.sub(r"\s+", " ", statement).strip()
        if len(label) > 150:
            label = label[:147] + "..."
        self.raw(f"begin({jstr(label)});", statement, "done();")

    def block(self, opener, build):
        """Emit `opener {`, then build(self) one level deeper, then `}`."""
        self.raw(opener + " {")
        self.indent += 2
        build(self)
        self.indent -= 2
        self.raw("}")

    def text(self):
        return "\n".join(self.lines)
