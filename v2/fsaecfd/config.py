"""Reads, upgrades, checks and resolves V2 case configs.

Pipeline (see load_case_text): parse -> version -> migrate -> defaults -> schema -> cross-checks
-> strip x_ keys -> read-only Case. Every stage reports all of its problems at once, each with the
JSON path it refers to, before anything reaches the macro generator.
"""
import copy
import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

import jsonschema

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema" / "cfd-config.schema.json"

# The newest format this reader understands. Bump MINOR for additive schema changes;
# bump MAJOR for breaking ones and add MIGRATIONS[old_major] to upgrade old files.
CURRENT_VERSION = (1, 0)

# MIGRATIONS[n] takes a config at major version n and returns it at major version n + 1.
MIGRATIONS = {}

FLOW = (0.0, 1.0, 0.0)
UP = (0.0, 0.0, 1.0)
_NAMED_DIRECTIONS = {
    "flow": FLOW, "-flow": (0.0, -1.0, 0.0), "up": UP, "-up": (0.0, 0.0, -1.0),
    "+x": (1.0, 0.0, 0.0), "-x": (-1.0, 0.0, 0.0), "+y": (0.0, 1.0, 0.0),
    "-y": (0.0, -1.0, 0.0), "+z": (0.0, 0.0, 1.0), "-z": (0.0, 0.0, -1.0),
}


class ConfigError(Exception):
    """A config could not be used. `messages` lists every problem found."""

    def __init__(self, source, messages):
        self.source = source
        self.messages = list(messages)
        super().__init__(f"{source}: {len(self.messages)} problem(s)\n" + "\n".join("  " + m for m in self.messages))


@dataclass(frozen=True)
class Part:
    id: str
    star_name: str
    role: str
    optional: bool
    motion: MappingProxyType


class Case:
    """A checked config. `data` is the full config as read-only mappings and tuples."""

    flow = FLOW
    up = UP

    def __init__(self, data, source, sha256):
        self.data = _freeze(data)
        self.source = source
        self.sha256 = sha256
        self.parts = tuple(Part(p["id"], p["star_name"], p["role"], p["optional"], _freeze(p.get("motion", {"kind": "none"})))
                           for p in data["geometry"]["parts"])
        self._parts_by_id = {p.id: p for p in self.parts}

    @property
    def kind(self):
        return self.data["case"]["kind"]

    @property
    def symmetry(self):
        return self.data["case"]["symmetry"]

    def part(self, part_id):
        return self._parts_by_id[part_id]

    def resolve_parts(self, refs):
        """'*' -> every part (optional ones included; check Part.optional). Otherwise the listed parts."""
        if refs == "*":
            return self.parts
        return tuple(self._parts_by_id[r] for r in refs)

    @staticmethod
    def direction(value):
        """Named direction or 3-vector -> unit vector tuple."""
        if isinstance(value, str):
            return _NAMED_DIRECTIONS[value]
        n = math.sqrt(sum(c * c for c in value))
        if n == 0:
            raise ValueError("zero-length direction")
        return tuple(float(c) / n for c in value)


# ---------------------------------------------------------------- public entry points
def load_case(path):
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise ConfigError(str(path), [f"cannot read file: {error.strerror or error}"]) from None
    return load_case_text(text, source=str(path))


def load_case_text(text, source="<string>"):
    sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise ConfigError(source, [f"line {error.lineno}, column {error.colno}: invalid JSON: {error.msg}"]) from None
    if not isinstance(data, dict):
        raise ConfigError(source, ["(top level): must be a JSON object"])

    data = _upgrade(data, source)
    data = _apply_defaults(copy.deepcopy(data))
    _raise_if(source, schema_errors(data))
    _raise_if(source, cross_check(data))
    return Case(_strip_extension_keys(data), source, sha256)


def _raise_if(source, messages):
    if messages:
        raise ConfigError(source, messages)


# ---------------------------------------------------------------- version and migration
def _upgrade(data, source):
    raw = data.get("format_version")
    match = re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", raw) if isinstance(raw, str) else None
    if not match:
        raise ConfigError(source, ['format_version: missing or not "major.minor" (e.g. "1.0")'])
    version = (int(match.group(1)), int(match.group(2)))
    current = f"{CURRENT_VERSION[0]}.{CURRENT_VERSION[1]}"
    if version > CURRENT_VERSION:
        raise ConfigError(source, [f"format_version: {raw} is newer than this reader supports ({current}); "
                                   "update the generator"])
    major = version[0]
    while major < CURRENT_VERSION[0]:
        if major not in MIGRATIONS:
            raise ConfigError(source, [f"format_version: no migration from {major}.x"])
        data = MIGRATIONS[major](copy.deepcopy(data))
        major += 1
    if version[0] < CURRENT_VERSION[0]:
        data["format_version"] = current
    return data


# ---------------------------------------------------------------- defaults
def _apply_defaults(data):
    """Fill optional fields. Tolerates malformed input; the schema reports that afterwards."""
    parts = _get(data, "geometry", "parts")
    if isinstance(parts, list):
        for part in parts:
            if isinstance(part, dict):
                part.setdefault("optional", False)
                if part.get("role") == "wheel":
                    part.setdefault("motion", {"kind": "none"})
    mesh = data.get("mesh")
    if isinstance(mesh, dict):
        mesh.setdefault("surface_controls", [])
        mesh.setdefault("refinements", [])
    outputs = data.get("outputs")
    if isinstance(outputs, dict):
        for key in ("reports", "scenes", "exports"):
            outputs.setdefault(key, [])
    return data


def _get(data, *keys):
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


# ---------------------------------------------------------------- schema validation
_schema = None


def _validator():
    global _schema
    if _schema is None:
        _schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(_schema)
    return jsonschema.Draft202012Validator(_schema)


def schema_errors(data):
    messages = []
    for error in _validator().iter_errors(data):
        messages.extend(_explain(error))
    return sorted(set(messages))


_ID_PATTERN = "^(?!x_)[a-z][a-z0-9_]*$"
_TYPE_NAMES = {"number": "a number", "integer": "a whole number", "string": "text", "boolean": "true or false",
               "object": "an object", "array": "a list", "null": "null"}


def _path(parts):
    out = ""
    for p in parts:
        out += f"[{p}]" if isinstance(p, int) else (f".{p}" if out else str(p))
    return out or "(top level)"


def _explain(error):
    """Turn one jsonschema error into readable messages."""
    where = _path(error.absolute_path)
    v, schema, inst = error.validator, error.schema, error.instance
    if v == "oneOf":
        return _explain_one_of(error, where)
    if v == "additionalProperties":
        known = set(schema.get("properties", {}))
        extra = sorted(k for k in inst if k not in known and not k.startswith("x_"))
        return [f"{where}: unknown key '{k}'" + _suggest(k, known) for k in extra]
    if v == "required":
        missing = [k for k in error.validator_value if k not in inst]
        return [f"{where}: missing required key '{k}'" for k in missing]
    if v == "const":
        return [f"{where}: must be {json.dumps(error.validator_value)}, got {json.dumps(inst)}"]
    if v == "enum":
        return [f"{where}: must be one of {', '.join(map(json.dumps, error.validator_value))}, got {json.dumps(inst)}"]
    bounds = {"exclusiveMinimum": "greater than", "minimum": "at least",
              "exclusiveMaximum": "less than", "maximum": "at most"}
    if v in bounds:
        return [f"{where}: must be {bounds[v]} {error.validator_value:g}, got {json.dumps(inst)}"]
    if v == "type":
        return [f"{where}: must be {_TYPE_NAMES.get(error.validator_value, error.validator_value)}, got {json.dumps(inst)}"]
    if v == "pattern" and error.validator_value == _ID_PATTERN:
        return [f"{where}: {json.dumps(inst)} is not a valid id (lowercase letters, digits, underscores; "
                "starts with a letter; not x_)"]
    return [f"{where}: {error.message}"]


def _explain_one_of(error, where):
    inst = error.instance
    branches = error.validator_value
    for key in ("kind", "mode"):
        tags = [b.get("properties", {}).get(key, {}).get("const") for b in branches]
        if not isinstance(inst, dict) or not all(isinstance(t, str) for t in tags):
            continue
        if key not in inst:
            return [f"{where}: missing required key '{key}' (one of: {', '.join(tags)})"]
        if inst[key] not in tags:
            return [f"{where}.{key}: unknown {key} {json.dumps(inst[key])}; expected one of: {', '.join(tags)}"]
        index = tags.index(inst[key])
        messages = []
        for sub in error.context:
            if sub.relative_schema_path and sub.relative_schema_path[0] == index:
                messages.extend(_explain(sub))
        return messages or [f"{where}: does not match {key} {json.dumps(inst[key])}"]
    # Untagged choice (e.g. "*" or a list of ids; a named direction or a vector).
    descriptions = [_describe(b) for b in branches]
    return [f"{where}: must be {' or '.join(descriptions)}, got {json.dumps(inst)}"]


def _describe(branch):
    if "const" in branch:
        return json.dumps(branch["const"])
    if "enum" in branch:
        return "one of " + ", ".join(branch["enum"])
    if "$ref" in branch:
        name = branch["$ref"].rsplit("/", 1)[-1]
        return {"vec3": "a 3-number vector"}.get(name, name)
    if branch.get("type") == "array":
        return "a list of part ids"
    return branch.get("type", "a valid value")


def _suggest(word, choices):
    import difflib
    close = difflib.get_close_matches(word, choices, n=1)
    return f" (did you mean '{close[0]}'?)" if close else ""


# ---------------------------------------------------------------- cross-checks
def cross_check(d):
    """Rules JSON Schema cannot express. Assumes the config passed schema validation."""
    errors = []
    case, geometry, mesh, outputs = d["case"], d["geometry"], d["mesh"], d["outputs"]
    parts = geometry["parts"]
    part_ids = [p["id"] for p in parts]
    roles = {p["id"]: p["role"] for p in parts}

    _unique(errors, [(f"geometry.parts[{i}].id", p["id"]) for i, p in enumerate(parts)], "part id")
    named = []
    for section, key in (("mesh", "surface_controls"), ("mesh", "refinements"),
                         ("outputs", "reports"), ("outputs", "scenes"), ("outputs", "exports")):
        named += [(f"{section}.{key}[{i}].id", item["id"]) for i, item in enumerate(d[section][key])]
    _unique(errors, named, "id")

    def check_refs(where, refs):
        if refs == "*":
            return
        for i, ref in enumerate(refs):
            if ref not in roles:
                errors.append(f"{where}[{i}]: unknown part id '{ref}'" + _suggest(ref, part_ids)
                              + f" (known: {', '.join(part_ids)})")

    for i, c in enumerate(mesh["surface_controls"]):
        check_refs(f"mesh.surface_controls[{i}].parts", c["parts"])
    for i, r in enumerate(mesh["refinements"]):
        if "parts" in r:
            check_refs(f"mesh.refinements[{i}].parts", r["parts"])
    for i, r in enumerate(outputs["reports"]):
        check_refs(f"outputs.reports[{i}].parts", r["parts"])
        if isinstance(r["direction"], list) and not any(r["direction"]):
            errors.append(f"outputs.reports[{i}].direction: zero-length vector")

    # Case shape.
    if case["symmetry"]["kind"] == "plane" and case["kind"] != "car":
        errors.append("case.symmetry: a symmetry plane is only allowed for case kind 'car'")
    if case["kind"] == "isolated_part" and len(parts) != 1:
        errors.append(f"geometry.parts: an isolated_part case needs exactly one part, got {len(parts)}")
    for i, p in enumerate(parts):
        if p.get("motion", {"kind": "none"})["kind"] != "none" and p["role"] != "wheel":
            errors.append(f"geometry.parts[{i}].motion: only parts with role 'wheel' can move")
    for i, s in enumerate(outputs["scenes"]):
        if s["kind"] == "velocity_lic_section" and (case["kind"] != "car" or "wheel" not in roles.values()):
            errors.append(f"outputs.scenes[{i}]: velocity_lic_section needs a car case with wheel parts "
                          "(its position is measured to the outermost tire)")

    # Mesh sizes.
    surface = mesh["surface"]
    if surface["minimum_frac"] > surface["target_frac"]:
        errors.append("mesh.surface: minimum_frac must not exceed target_frac")
    for i, c in enumerate(mesh["surface_controls"]):
        if "minimum_frac" in c and c["minimum_frac"] > c["target_frac"]:
            errors.append(f"mesh.surface_controls[{i}]: minimum_frac must not exceed target_frac")
    for i, r in enumerate(mesh["refinements"]):
        if r["kind"] == "box":
            _min_below_max(errors, f"mesh.refinements[{i}]", r["min_m"], r["max_m"])

    # Domain and ground.
    domain, ground = d["domain"], d["ground"]
    faces_key = {"padding_m": "padding_m", "padding_ref_lengths": "padding_ref_lengths"}.get(domain["mode"])
    if faces_key:
        has_bottom = "bottom" in domain[faces_key]
        if ground["kind"] == "none" and not has_bottom:
            errors.append(f"domain.{faces_key}: 'bottom' is required when ground.kind is 'none'")
        if ground["kind"] != "none" and has_bottom:
            errors.append(f"domain.{faces_key}.bottom: not allowed with a ground (the floor is the bottom)")
    if domain["mode"] == "explicit":
        _min_below_max(errors, "domain", domain["min_m"], domain["max_m"])
        height = ground.get("height", {})
        if ground["kind"] == "moving" and not (height.get("mode") == "absolute"
                                               and height["z_m"] == domain["min_m"][2]):
            errors.append("ground.height: with an explicit domain the floor is the domain's bottom face; "
                          f'use {{"mode": "absolute", "z_m": {domain["min_m"][2]:g}}}')
        sym = case["symmetry"]
        if sym["kind"] == "plane":
            side = "max_m" if sym["keep"] == "negative" else "min_m"
            if domain[side][0] != sym["coordinate_m"]:
                errors.append(f"domain.{side}[0]: must equal the symmetry plane x = {sym['coordinate_m']}")

    # Measurements.
    measured = geometry["measurements"]
    if measured is not None:
        for key, m in measured["parts"].items():
            if key not in roles:
                errors.append(f"geometry.measurements.parts.{key}: not a declared part id")
            axle = m.get("axle")
            if axle and not any(axle["direction"]):
                errors.append(f"geometry.measurements.parts.{key}.axle.direction: zero-length vector")
        boxes = [m["bounds_m"] for m in measured["parts"].values()]
        if boxes:
            lo = [min(b[0][k] for b in boxes) for k in range(3)]
            hi = [max(b[1][k] for b in boxes) for k in range(3)]
            if domain["mode"] == "explicit":
                for k, axis in enumerate("xyz"):
                    if domain["min_m"][k] > lo[k] or domain["max_m"][k] < hi[k]:
                        errors.append(f"domain: explicit box does not contain the measured geometry on {axis} "
                                      f"({lo[k]:g} to {hi[k]:g} m)")
            height = ground.get("height", {})
            if ground["kind"] == "moving" and height.get("mode") == "absolute" and height["z_m"] > lo[2] + 1e-6:
                errors.append(f"ground.height.z_m: {height['z_m']:g} m is above the measured lowest point "
                              f"{lo[2]:g} m, so the floor would cut into the car")
    return errors


def _unique(errors, located, label):
    seen = {}
    for where, value in located:
        if value in seen:
            errors.append(f"{where}: duplicate {label} '{value}' (first used at {seen[value]})")
        else:
            seen[value] = where


def _min_below_max(errors, where, lo, hi):
    for k, axis in enumerate("xyz"):
        if not lo[k] < hi[k]:
            errors.append(f"{where}: min_m[{k}] must be less than max_m[{k}] ({axis})")


# ---------------------------------------------------------------- helpers
def _strip_extension_keys(value):
    if isinstance(value, dict):
        return {k: _strip_extension_keys(v) for k, v in value.items() if not k.startswith("x_")}
    if isinstance(value, list):
        return [_strip_extension_keys(v) for v in value]
    return value


def _freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(v) for v in value)
    return value
