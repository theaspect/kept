"""The settings page (Q45, Q46): <kept-settings> draws the catalog (core/catalog.py, D158: the declarations, the
checks, the layering and this PC's health live in the core; this file only shapes them for the page)."""

import sqlite3
from typing import Any

from kept.core import settings as settings_file
from kept.core.catalog import (  # noqa: F401
    APPLIES,
    FILE_NAMES,
    LOG_LEVELS,
    MB,
    SECTIONS,
    SETTINGS,
    Invalid,
    change,
    dataclass_names,
    health,
    known_mirrors,
    mirror_test,
    state,
    value_of,
)

# ---- the page: <kept-settings> (60-FRONTEND step 3) draws it from catalog_json ----


def _choices(name: str, spec: dict[str, Any], value: Any, devices: list[dict[str, Any]]) -> list[list[Any]]:
    """A choice's or a GPU's options as [value, label] pairs; a GPU no longer found stays listed."""
    if spec["kind"] == "choice":
        return [[k, label] for k, label in spec["choices"].items()]
    items = [[-1, "Automatic: the first dedicated card"]] + [
        [i, f"{d['name']} · {d['type']}"] for i, d in enumerate(devices)
    ]
    if value not in [i for i, _ in items]:
        items.append([value, f"device {value} (not found now)"])
    return items


def _described(
    db: sqlite3.Connection, name: str, spec: dict[str, Any], devices: list[dict[str, Any]]
) -> dict[str, Any]:
    """One setting as the page draws it: its declaration, the text of its default, and its state now."""
    st = state(db, name)
    found = {
        "name": name,
        "label": spec["label"],
        "help": spec.get("help", ""),
        "kind": spec["kind"],
        "applies": spec["applies"],
        "advanced": bool(spec.get("advanced")),
        "default_text": _default_text(spec, st["default"]),
        "state": st,
    }
    for key in ("placeholder", "rows", "unit", "scale", "min", "max", "step", "presets"):
        if key in spec:
            found[key] = spec[key]
    if spec["kind"] in ("choice", "gpu"):
        found["choices"] = _choices(name, spec, st["value"], devices)
    if spec["kind"] == "order":
        found["options"] = [[k, title, about] for k, (title, about) in spec["options"].items()]
    if spec["kind"] == "mirrors":
        found["known"] = known_mirrors()
    if callable(spec.get("extra")):  # a module's setting: what its editor needs (copies.py: the chats)
        found.update(spec["extra"](db))
    return found


def catalog_json(db: sqlite3.Connection) -> dict[str, Any]:
    """GET /api/settings: the sections and their settings (declaration, default, state), the files under the page's
    changes (Q83), and the words for when a change applies."""
    from kept.steps import gpu

    devices = gpu.devices()
    sections = []
    for key, (icon, title, about, advanced) in SECTIONS.items():
        sections.append(
            {
                "key": key,
                "icon": icon,
                "title": title,
                "about": about,
                "advanced": advanced,
                "settings": [
                    _described(db, name, spec, devices) for name, spec in SETTINGS.items() if name.startswith(key + ".")
                ],
            }
        )
    files = [
        {"label": FILE_NAMES[label], "key": label, "path": str(file), "exists": file.exists()}
        for label, file in (("program", settings_file.PROGRAM_FILE), ("data", settings_file.SETTINGS_FILE))
    ]
    return {"sections": sections, "files": files, "applies": APPLIES}


def page_html() -> str:
    """The body of /settings: the component; it reads /api/settings and the PC's health."""
    return (
        "<style>body:has(kept-settings) main { max-width:1140px; padding-right:16px; }</style>"
        '<kept-settings></kept-settings><script type="module" src="/static/components/settings.js"></script>'
    )


def _with_unit(number: float, unit: str) -> str:
    """'1 file', '16 files', '0.05 share': a count's word in the singular for exactly one."""
    singular = {
        "files": "file",
        "runs": "run",
        "threads": "thread",
        "minutes": "minute",
        "seconds": "second",
        "messages": "message",
        "days": "day",
    }
    word = singular.get(unit, unit) if number == 1 else unit
    return f"{number:.12g} {word}".strip()


def _default_text(spec: dict[str, Any], default: Any) -> str:
    kind = spec["kind"]
    if kind == "bool":
        return "on" if default else "off"
    if kind == "choice":
        return spec["choices"].get(default, str(default))
    if kind == "gpu":
        return "automatic" if default == -1 else f"device {default}"
    if kind in ("int", "float", "bytes"):
        return _with_unit(default / spec.get("scale", 1), spec.get("unit", ""))
    if kind == "order":  # by their names, not their keys: "X captions, then Whisper"
        return ", then ".join(spec["options"][k][0] for k in default if k in spec["options"]) or "none"
    if kind == "list":
        return ", ".join(default) or "none"
    if kind in ("mirrors", "translations"):
        return f"{len(default)} built in"
    if kind == "prompt":
        return "the built-in question"
    if kind in ("copy_sets", "styles"):
        return "none"
    return str(default) or "empty"
