"""Start with Windows as a module of its own (D209, D210): its item in the tray icon's menu, ticked when kept starts
at sign-in, a click switching it. The Startup folder's shortcut itself is the installer's (core/install.py), as are
the Start menu's and the desktop's; Settings and `kept setup startup` switch the same shortcut."""

import logging

from kept.core import install, registry

log = logging.getLogger("kept.startup")


def ticked() -> bool | None:
    """Whether kept starts at sign-in; None where it cannot be switched (the source tree, not Windows)."""
    state = install.startup_state()
    return None if state["possible"] else bool(state["on"])


def switch() -> None:
    on = install.set_startup(not install.startup_state()["on"])
    log.info("tray: kept %s when the user signs in to Windows", "starts" if on else "no longer starts")


MANIFEST = registry.register(
    registry.Manifest(
        name="startup",
        title="Start with Windows",
        contributes={"kept.tray": (registry.TrayItem("Start with Windows", switch, ticked),)},
    )
)
