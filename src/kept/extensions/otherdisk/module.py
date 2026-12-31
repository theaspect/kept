"""Stored files on another disk as a module of its own (D256, D257): its step (each file beside the archive moved to
where Settings, Media storage puts it, one checked file at a time), its circle on the run's strip (held while the
other disk does not answer), and this PC's health line. Its settings are Media storage's (core/catalog.py), as
where a file is kept is the media store's; each file's place is recorded in it (store/media.py, store/otherdisk.py)."""

import logging
from typing import TYPE_CHECKING, Any

from kept.core import components, registry
from kept.extensions.otherdisk import commands, guide, mover
from kept.store import otherdisk

if TYPE_CHECKING:
    from kept.core.settings import Settings

log = logging.getLogger("kept.otherdisk")


def _steps(settings: "Settings", chat_id: int | None = None, label: str = "") -> list[mover.MoveStep]:
    """Its step while an other disk is chosen, or while files are still on one (the setting emptied: they come
    back); none for one chat, as the files are the archive's."""
    if chat_id is not None:
        return []
    if settings.media.elsewhere or _files_elsewhere():
        return [mover.MoveStep(settings.media, busy=busy_files(settings))]
    return []


def busy_files(settings: "Settings") -> Any:
    """The files every other step still has work for (their own look at what is left: a step's work is keyed by the
    file's sha256), for the move to leave on this PC until they are done (elsewhere_after_steps)."""

    def busy(db: Any) -> set[str]:
        from kept.core import dataflow

        found: set[str] = set()
        for step in dataflow.steps(settings):
            if getattr(step, "name", "") == mover.MoveStep.name:
                continue
            try:
                found |= {w.key for w in step.pending(db)}
            except Exception as e:  # one step's look failing does not stop the move: its files are not held
                log.warning("other disk: %s's look at what it has left failed: %s", getattr(step, "name", step), e)
        return found

    return busy


def _files_elsewhere() -> bool:
    """Whether any stored file is on an other disk (the media store's index on `place` answers at once)."""
    from kept.store import archive

    try:
        db = archive.connect_readonly()
    except Exception:  # no archive yet
        return False
    try:
        return bool(otherdisk.places(db))
    finally:
        db.close()


def _away(settings: "Settings") -> str:
    folder = settings.media.elsewhere
    if folder and not otherdisk.reachable(folder):
        return f"{folder} is not reachable now (another network, or the disk asleep): it goes on when it answers"
    return ""


# What it needs to run (D239): told once, read by its circle and the Doctor
CONDITIONS = (
    components.Condition(
        "otherdisk.chosen", components.SETTING,
        lambda settings, chosen: "" if settings.media.elsewhere else "no other disk: Settings, Media storage names one",
    ),
    components.Condition("otherdisk.reachable", components.HERE, lambda settings, chosen: _away(settings)),
)  # fmt: skip
COMPONENT = components.Component(
    "otherdisk",
    "Stored files on another disk",
    conditions=tuple(c.id for c in CONDITIONS),
    step=mover.MoveStep.name,
    what=mover.MoveStep.doctor,
    unit="file",
)


def health(current: "Settings") -> list[dict[str, Any]]:
    """This PC, for the other disk: whether it answers, and how copies are checked."""
    rules = current.media
    if not rules.elsewhere:
        return []
    if not otherdisk.reachable(rules.elsewhere):
        return [{"what": "Other disk", "state": "warn", "detail": _away(current)}]
    how = (
        f"each copy checked on it over SSH ({rules.ssh_host})"
        if mover.ssh_client(rules) and rules.ssh_host and rules.ssh_folder
        else "each copy read back and checked here"
    )
    return [{"what": "Other disk", "state": "ok", "detail": f"{rules.elsewhere}: {how}"}]


MANIFEST = registry.register(
    registry.Plugin(
        name="otherdisk",
        title="Stored files on another disk",
        contributes={
            "kept.stages": (
                registry.Stage(
                    mover.MoveStep.phase,
                    "🗄",
                    "Other disk",
                    90,
                    off=components.off("otherdisk"),
                    held=components.held("otherdisk"),
                ),
            ),
            "kept.health": (health,),
            "kept.dataflow": (registry.Dataflow(accepts=mover.MoveStep.accepts, produces=mover.MoveStep.produces),),
            "kept.steps": (_steps,),
            "kept.components": (COMPONENT,),
            "kept.commands": (commands.GROUPS,),
        },
        services={
            components.SERVICE: tuple(components.condition(c) for c in CONDITIONS),
            "other-disk-check": registry.Service(guide.check),  # the guide's checks (D257)
        },
    )
)
