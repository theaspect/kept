"""The setup guide's state and choices (D085; lean core item 17b, D162): the first start's questions in order, each
saying what it is for, for someone who has never heard of an API key. Its page (viewer/setup_page.py, one component,
web/components/setup.js) draws `state_json` (/api/setup) and `kept setup` prints it; both make the same choices
here. The page reuses the pieces the other pages have: the secret store's essentials, the Telegram login, the
checks of the settings page. Choosing what kept does with files (`LEVELS`) changes the settings as the settings page
would and queues the model downloads; what a module offers apart (finding people: faces are biometric data, D169) is
a switch of its own. Finished (or skipped) is kept in the archive's meta table; until then the home
page offers the guide and the first start opens it."""

import shutil
import sqlite3
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from kept.core import config, registry
from kept.core import settings as settings_file

# What kept does with files, in three sizes; each module says its part of each (D215: its manifest's `levels`)
LEVEL_NAMES = ("light", "recommended", "best")
CHECKS_LEFT_OUT: tuple[str, ...] = ()  # optional extras: not part of getting started
# the core's own checks the guide shows, in plain words (the modules': their manifests' `guide_checks`)
CORE_CHECKS = {"Telegram connection": ("Reaching Telegram", False)}
# its points (D215, D218), each contribution a module's part:
# - a level's: "light" | "recommended" | "best" -> {"settings": {"section.field": value}, "models": [its downloads]}
LEVELS = registry.declare(registry.Point("kept.levels", dict))
# - its checks the guide shows: what -> (plain words, needs models: left out when Light, which wants none, is chosen)
CHECKS = registry.declare(registry.Point("kept.guide-checks", dict))
# - what the guide offers to turn on apart from the levels (D169)
OFFERS = registry.declare(registry.Point("kept.offer", registry.Offer))


def levels() -> dict[str, dict[str, Any]]:
    """Each level: the settings it sets and the models it needs, every module's part in the build's order."""
    found: dict[str, dict[str, Any]] = {name: {"settings": {}, "models": []} for name in LEVEL_NAMES}
    for parts in registry.contributions(LEVELS):
        for name, part in parts.items():
            found[name]["settings"].update(part.get("settings", {}))
            found[name]["models"] += [m for m in part.get("models", []) if m not in found[name]["models"]]
    return found


def checks() -> dict[str, dict[str, Any]]:
    """The checks the guide shows (the settings page's, by their `what`): their plain words, and whether they matter
    only with models (left out when Light is chosen)."""
    every = dict(CORE_CHECKS)
    for theirs in registry.contributions(CHECKS):
        every.update(theirs)
    return {what: {"plain": plain, "models": models} for what, (plain, models) in every.items()}


def _meta(db: sqlite3.Connection, key: str) -> str | None:
    try:
        row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def _free(folder: Path) -> int:
    """Free bytes on the data folder's disk (the folder or the nearest parent that exists)."""
    for place in (folder, *folder.parents):
        if place.exists():
            return shutil.disk_usage(place).free
    return 0


def _level_now() -> str:
    """Which level the settings match now ("" for none: chosen by hand on the settings page)."""
    current = settings_file.load()

    def now(name: str) -> Any:
        section, _, field = name.partition(".")
        value = getattr(getattr(current, section, None), field, None)
        return list(value) if isinstance(value, tuple) else value

    return next(
        (
            key
            for key, level in levels().items()
            if all(now(name) == value for name, value in level["settings"].items())
        ),
        "",
    )


def state_json(db: sqlite3.Connection) -> dict[str, Any]:
    """Each step's state, for the guide: the folder and its free space, the secret store, Telegram, the level and its
    models, whether a chat is archived yet; and whether the guide was finished."""
    from kept.core import registry
    from kept.keys import vault
    from kept.steps import models
    from kept.store import datafolder

    folder: dict[str, Any] = {**datafolder.summary(), "models": models.listing()}
    try:
        store = vault.VAULT.status()
        lock = {"exists": store["exists"], "open": store["open"]}
    except vault.VaultError as e:
        lock = {"exists": False, "open": False, "error": str(e)}
    telegram = registry.service("sign-in-state")()  # the source's login (Telegram's pages.py)
    saved = db.execute("SELECT chat_id FROM chats WHERE kind = 'saved' LIMIT 1").fetchone()
    messages = db.execute("SELECT count(*) FROM messages").fetchone()[0]
    chats = db.execute("SELECT count(*) FROM chats WHERE lists != '[]'").fetchone()[0]  # the user's own list
    level = _meta(db, "setup_level") or _level_now()
    states = {m["key"]: m for m in folder["models"]}
    every = levels()
    wanted = every.get(level, {}).get("models", [])

    def model(k: str) -> dict[str, Any]:
        return {
            "key": k,
            "title": states[k]["title"],
            "what": states[k]["what"],  # its download now
            "bytes": states[k]["bytes_total"],
            "state": states[k]["state"],
            "have": states[k].get("bytes", 0),
        }

    return {
        "folder": {"path": folder["folder"], "free": _free(Path(folder["folder"])), "pending": folder["pending"]},
        "lock": {**lock, "hello": sys.platform == "win32"},
        "telegram": {
            "keys": telegram["keys"],
            "login_stored": telegram["login_stored"],
            "signed_in": telegram["login"].get("step") == "ready" or telegram["login_stored"],
            "login_step": telegram["login"].get("step", "idle"),
        },  # a login under way: which step
        "level": level,
        "chosen": bool(_meta(db, "setup_level")),  # in the guide (the defaults match a level too: Best, D087)
        "levels": {
            key: {
                "models": [model(k) for k in value["models"] if k in states],
                "bytes": sum(
                    states[k]["bytes_total"] for k in value["models"] if k in states and states[k]["state"] != "present"
                ),
            }
            for key, value in every.items()
        },
        "checks": checks(),
        "models_ready": all(states.get(k, {}).get("state") == "present" for k in wanted),
        "offers": _offers(model, states),
        "saved_chat": saved[0] if saved else None,
        "chats": chats,
        "messages": messages,
        "done": bool(_meta(db, "setup_done")),
        "checks_left_out": list(CHECKS_LEFT_OUT),
        "install": install_state(db),
        "hello": hello_state(db),
    }


_hello_found: dict[str, Any] = {}  # asked of Windows once per serve (the guide reads the state every few seconds)


def _hello() -> dict[str, Any]:
    """Whether Windows Hello is set up here and whether kept's key is in it; no prompt."""
    if not _hello_found:
        if sys.platform != "win32":
            _hello_found.update(available=False, exists=False, error="")
        else:
            from kept.keys import hello_key

            try:
                available = hello_key.is_supported()
                _hello_found.update(available=available, exists=available and hello_key.exists(), error="")
            except Exception as e:  # the DLL missing or Windows refusing: said, and the passphrase stays
                _hello_found.update(available=False, exists=False, error=str(e))
    return dict(_hello_found)


def hello_state(db: sqlite3.Connection) -> dict[str, Any]:
    """The Windows Hello step (D129): set up here or not, kept's key found from an earlier install or not, and what
    the user chose ("use", "recreate", "create", "passphrase")."""
    return {**_hello(), "choice": _meta(db, "setup_hello") or ""}


def choose_hello(db: sqlite3.Connection, choice: str) -> None:
    """The user's answer to the Windows Hello step. "recreate" deletes kept's key, so the lock made next creates a new
    one; a store an earlier kept made with the old key then opens with its recovery key only. The caller commits."""
    if choice not in ("use", "recreate", "create", "passphrase"):
        raise ValueError(f"no choice {choice!r}")
    if choice == "recreate":
        from kept.keys import hello_key, vault

        if vault.Vault.exists():
            raise ValueError("this kept's own lock uses the key: recreate it from the lock's settings instead")
        try:
            hello_key.delete(hello_key.KEY_NAME)
        except Exception as e:
            raise ValueError(f"Windows did not delete the key: {e}") from None
        _hello_found.clear()
    db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('setup_hello', ?)", (choice,))


def install_state(db: sqlite3.Connection) -> dict[str, Any]:
    """The install step (D128): where kept runs from, where it would go, its shortcuts, whether the step was done."""
    from kept.core import install

    return {
        "possible": install.possible(),
        "here": install.shown(config.ROOT),
        "default": install.shown(install.default_folder()),
        "there": config.ROOT.resolve() == install.default_folder().resolve(),
        "shortcuts": install.shortcuts_state(),
        "done": bool(_meta(db, "setup_install")),
        "data_shown": install.shown(config.DATA_DIR),
    }


def do_install(
    db: sqlite3.Connection, folder: str, start_menu: bool, desktop: bool, startup: bool = False
) -> Path | None:
    """Install as the step asks; the program folder kept must restart from, or None (it runs from there already).
    The caller commits."""
    from kept.core import install

    if not folder.strip():
        raise ValueError("a program folder, please")
    target = install.expand(folder)
    try:
        moved = install.install(target, start_menu, desktop, startup)
    except install.InstallError as e:
        raise ValueError(str(e)) from None
    target = target.resolve()
    db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('setup_install', ?)", (str(target),))
    return target if moved else None


def choose_data_folder(folder: str) -> None:
    """The archive's folder chosen in the guide: noted, and done when kept starts again (now, by the caller)."""
    from kept.core import install
    from kept.store import datafolder

    if not folder.strip():
        raise ValueError("a folder, please")
    try:
        datafolder.request_move(install.expand(folder))
    except datafolder.MoveError as e:
        raise ValueError(str(e)) from None


def choose_level(db: sqlite3.Connection, level: str) -> list[str]:
    """Set what kept does with files as the level says (as the settings page would); returns the models it needs
    that are not here yet, for the page to queue their downloads. The caller commits."""
    from kept.core import catalog
    from kept.steps import models

    chosen = levels().get(level)
    if chosen is None:
        raise ValueError(f"no level {level!r}")
    for name, value in chosen["settings"].items():
        catalog.change(db, name, value)
    db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('setup_level', ?)", (level,))
    states = {m["key"]: m["state"] for m in models.listing()}
    return [k for k in chosen["models"] if states.get(k) != "present"]


def _offers(model: Callable[[str], dict[str, Any]], states: dict) -> list[dict[str, Any]]:
    """What the modules offer to turn on beside the levels (D169): each with its switch now and its downloads."""
    from kept.core import catalog

    current = settings_file.load()
    return [
        {
            "name": m.name,
            "title": offer.title,
            "what": offer.what,
            "on": bool(catalog.value_of(current, offer.setting)),
            "models": [model(k) for k in offer.models if k in states],
        }
        for m, offer in registry.contributors(OFFERS)
    ]


def choose_offer(db: sqlite3.Connection, name: str, on: bool) -> list[str]:
    """Turn what a module offers on or off (as the settings page would); returns, when on, the models it needs that
    are not here yet, for the page to queue their downloads. The caller commits."""
    from kept.core import catalog
    from kept.steps import models

    offer = next((offer for m, offer in registry.contributors(OFFERS) if m.name == name), None)
    if offer is None:
        raise ValueError(f"nothing offered as {name!r}")
    catalog.change(db, offer.setting, bool(on))
    if not on:
        return []
    states = {m["key"]: m["state"] for m in models.listing()}
    return [k for k in offer.models if states.get(k) != "present"]


def finish(db: sqlite3.Connection) -> None:
    """The guide was finished or skipped: the home page stops offering it. The caller commits."""
    db.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES ('setup_done', ?)",
        (datetime.now(UTC).isoformat(timespec="seconds"),),
    )


def needed() -> bool:
    """Whether to offer the guide: not finished, and kept cannot archive yet (no secret store, or no Telegram
    login), or nothing is archived."""
    from kept.keys import vault
    from kept.store import archive

    try:
        db = archive.connect_readonly()
        try:
            if _meta(db, "setup_done"):
                return False
            messages = db.execute("SELECT 1 FROM messages LIMIT 1").fetchone() is not None
        finally:
            db.close()
    except sqlite3.Error:
        return True
    return not (vault.Vault.exists() and (config.TDLIB_DIR / "td.binlog").exists() and messages)
