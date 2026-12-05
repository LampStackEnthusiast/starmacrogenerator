"""Deterministic, compact JSON layout for config files written by tools.

Small values stay on one line; anything that doesn't fit in WIDTH characters is split one item per line.
The top two levels are always split so sections stay easy to scan and diff.
"""
import json

WIDTH = 116
INDENT = "  "


def dumps(value):
    return _format(value, 0, 0) + "\n"


def _inline(value):
    return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))


def _format(value, level, used):
    flat = _inline(value)
    if not isinstance(value, (dict, list)) or not value:
        return flat
    if level >= 2 and len(INDENT * level) + used + len(flat) <= WIDTH:
        return flat
    pad = INDENT * (level + 1)
    if isinstance(value, dict):
        items = []
        for key, item in value.items():
            prefix = json.dumps(key, ensure_ascii=False) + ": "
            items.append(pad + prefix + _format(item, level + 1, len(prefix)))
        return "{\n" + ",\n".join(items) + "\n" + INDENT * level + "}"
    items = [pad + _format(item, level + 1, 0) for item in value]
    return "[\n" + ",\n".join(items) + "\n" + INDENT * level + "]"
