"""People as a module of its own (D144; the user: "identify person faces like Synology does, so I could merge photos
into one person or extract"): its settings ([faces], off until the user turns it on: faces are biometric data), its
step (faces found and grouped, on the processor), its page (/people), its routes and its tables. Nothing it does
leaves this PC; ONNX Runtime's telemetry is off (onnx.py)."""

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from kept.core import components, registry
from kept.extensions.people import people
from kept.steps.models import File, Model

if TYPE_CHECKING:
    from kept.core.settings import Settings
    from kept.extensions.people.faces import Engine

# a `kept people` action: the archive and the command's words -> its exit code
Command = Callable[[sqlite3.Connection, list[str]], int]

log = logging.getLogger("kept.people")


@dataclass(frozen=True)
class FacesSettings:
    """People (people.py)."""

    enabled: bool = False  # faces are found only once the user turns it on
    same_person: float = 0.45  # how alike two faces' fingerprints are to be grouped as one person (cosine)
    min_face: int = 40  # smaller faces (pixels, the picture decoded to 1280 at most) are passed over
    threads: int = 2  # the processor's threads it uses


def parse_settings(values: dict[str, Any]) -> FacesSettings:
    d = FacesSettings()
    return FacesSettings(
        enabled=bool(values.get("enabled", d.enabled)),
        same_person=min(0.9, max(0.2, float(values.get("same_person", d.same_person)))),
        min_face=max(16, int(values.get("min_face", d.min_face))),
        threads=max(1, int(values.get("threads", d.threads))),
    )


OPENCV_ZOO = (
    "https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7/models"
)
ORT_ZIP = "https://github.com/microsoft/onnxruntime/releases/download/v1.32.0/onnxruntime-win-x64-1.32.0.zip"
FACES = Model(
    "faces",
    "Faces: YuNet, SFace and ONNX Runtime",
    "finding faces in pictures and grouping them into people",
    (
        File(
            "face_detection_yunet_2026may.onnx",
            f"{OPENCV_ZOO}/face_detection_yunet/face_detection_yunet_2026may.onnx",
            229738,
            "ebafce4e3c118d6554634be5c27ab333b4c047a9a8c3faf1d7cf93101c22f0f0",
        ),
        File(
            "face_recognition_sface_2021dec.onnx",
            f"{OPENCV_ZOO}/face_recognition_sface/face_recognition_sface_2021dec.onnx",
            38696353,
            "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
        ),
        File(
            "onnxruntime-1.32.0/onnxruntime.dll",
            ORT_ZIP,
            20602168,
            "348c3d29d6995eee37e3451825eaddb7ea7400be3afda6ca2286b12bc775f042",
            member="onnxruntime-win-x64-1.32.0/lib/onnxruntime.dll",
            zip_size=96945131,
            zip_sha256="aaa1d04fcf86bd31e84b90bc0cbde80e632bd0720dcc5d8ba05c4fe45c09d127",
        ),
    ),
    needed=lambda settings: (
        "finding people is on" if getattr(settings, "faces", None) and settings.faces.enabled else ""
    ),
)


def _models_here(settings: "Settings", chosen: dict | None) -> str:
    from kept.extensions.people import faces

    try:
        make_engine(settings)
    except faces.Unavailable:
        return "the Faces models are missing (Settings, Data and models)"
    return ""


# What it needs to run (D239): told once, read by the Doctor
CONDITIONS = (
    components.Condition(
        "faces.enabled",
        components.SETTING,
        lambda settings, chosen: "" if settings.faces.enabled else "off in Settings",
    ),
    components.Condition("faces.models", components.HERE, _models_here),
)


def make_engine(settings: "Settings") -> "Engine":
    """The faces engine with the downloaded models, or faces.Unavailable saying what is missing."""
    from kept.extensions.people import faces

    detector, recognizer, runtime = (f.path() for f in FACES.files)
    return faces.Engine(runtime, detector, recognizer, settings.faces.threads, min_face=settings.faces.min_face)


def _steps(settings: "Settings", chat_id: int | None = None, label: str = "") -> list[people.FacesStep]:
    if not settings.faces.enabled:
        return []
    from kept.extensions.people import faces

    try:
        engine = make_engine(settings)
    except faces.Unavailable as e:
        log.warning("finding people cannot run here: %s", e)
        return []
    return [people.FacesStep(engine, settings.faces.same_person, chat_id)]


def health(current: "Settings") -> list[dict[str, Any]]:
    """This PC, for people: the models, ONNX Runtime and the picture decoder."""
    if not current.faces.enabled:
        return [{"what": "People (faces)", "state": "off", "detail": "off: Settings > People turns it on"}]
    from kept.extensions.people import faces

    try:
        make_engine(current).close()
    except faces.Unavailable as e:
        return [{"what": "People (faces)", "state": "warn", "detail": str(e)}]
    return [{"what": "People (faces)", "state": "ok", "detail": "YuNet and SFace on ONNX Runtime, on the processor"}]


def _settings() -> "Settings":
    from kept.core import settings

    return settings.load()


def overview(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    return people.overview(db, _settings())


def person(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    return people.person_view(db, str(request.get("key") or ""))


def _key(request: dict[str, Any], field: str = "key") -> str:
    key = str(request.get(field) or "")
    if not key or len(key) > 40 or key[0] not in "pgf":
        raise registry.Refused("which person?")
    return key


def rename(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    return {"key": people.name(db, _key(request), str(request.get("name") or ""))}


def hide(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    return {"key": people.hide(db, _key(request), bool(request.get("hidden")))}


def merge(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    keys = [str(k) for k in request.get("keys") or []][:500]
    if len(keys) < 2:
        raise registry.Refused("choose two people or more")
    for key in keys:
        _key({"key": key})
    return {"key": people.merge(db, keys, _key(request, "into"))}


def move(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    sha, n = str(request.get("sha") or ""), request.get("n")
    if len(sha) != 64 or not isinstance(n, int):
        raise registry.Refused("which face?")
    to = request.get("to")
    return {"key": people.move(db, sha, n, _key(request, "to") if to else None)}


# ---- `kept people` (its command group, named after the module: Q165)


def _cli(action: Command) -> Callable[[list[str]], int]:
    """A command's words -> its exit code: the archive opened for it, a refusal said plainly."""

    def run(rest: list[str]) -> int:
        import sys

        from kept.store import archive

        db = archive.connect()
        try:
            return action(db, rest)
        except registry.Refused as e:
            print(f"Not done: {e}", file=sys.stderr)
            return 1
        finally:
            db.close()

    return run


def _list(db: sqlite3.Connection, rest: list[str]) -> int:
    found = people.overview(db, _settings())
    for p in found["people"]:
        print(
            f"{p['key']:16} {p['name'] or '(unnamed)':30} {p['pictures']:>6,} pictures"
            + ("  hidden" if p["hidden"] else "")
        )
    print(
        f"{found['faces']:,} faces in {found['pictures_read']:,} pictures looked at; {found['once']:,} seen once "
        f"(not listed)" + ("" if found["enabled"] else "; finding people is off (Settings > People)")
    )
    return 0


def _name(db: sqlite3.Connection, rest: list[str]) -> int:
    if len(rest) < 2:
        raise registry.Refused("kept people name KEY NAME...")
    print(people.name(db, _key({"key": rest[0]}), " ".join(rest[1:]), how="command line"))
    return 0


def _merge(db: sqlite3.Connection, rest: list[str]) -> int:
    if len(rest) < 2:
        raise registry.Refused("kept people merge KEY KEY...: the first keeps its name")
    print(merge(db, {"keys": rest, "into": rest[0]})["key"])
    return 0


def _hide(hidden: bool) -> Command:
    def run(db: sqlite3.Connection, rest: list[str]) -> int:
        if len(rest) != 1:
            raise registry.Refused(f"kept people {'hide' if hidden else 'show'} KEY")
        print(people.hide(db, _key({"key": rest[0]}), hidden, how="command line"))
        return 0

    return run


def _faces(db: sqlite3.Connection, rest: list[str]) -> int:
    """One person's faces, the largest first, as its page shows them: each face's picture (SHA-256) and number in
    it, for `kept people move`, and its message."""
    from kept.core import shapes as options

    words = [w for w in rest if not w.startswith("--") and w != options.option(rest, "--limit")]
    if len(words) != 1:
        raise registry.Refused("kept people faces KEY [--limit N]")
    limit = options.int_option(rest, "--limit") or 300
    view = people.person_view(db, _key({"key": words[0]}), limit)
    print(
        f"{view['name'] or '(unnamed)'} ({view['key']}): {view['pictures']:,} pictures"
        + (f", the {len(view['faces']):,} largest faces" if view["total"] > len(view["faces"]) else "")
        + ("; hidden" if view["hidden"] else "")
    )
    for f in view["faces"]:
        where = f"chat {f['chat']}, message {f['message']}" if f["chat"] is not None else "in no stored message"
        print(f"  {f['sha']} {f['n']:>2}  {f['date'] or '':10}  {where}")
    return 0


def _move(db: sqlite3.Connection, rest: list[str]) -> int:
    """A face put with a named person (--to KEY), or taken out of its person (--out), as the page's Move to and Not
    them."""
    from kept.core import shapes as options

    words = [w for w in rest if not w.startswith("--") and w != options.option(rest, "--to")]
    to = options.option(rest, "--to")
    if len(words) != 2 or not words[1].isdigit() or bool(to) == ("--out" in rest):
        raise registry.Refused("kept people move SHA N --to KEY | --out (SHA and N from kept people faces)")
    found = move(db, {"sha": words[0], "n": int(words[1]), "to": to or None})
    print(f"moved to {found['key']}" if found["key"] else "taken out of its person")
    return 0


def _command_tree() -> dict[str, Any]:
    from kept.core.shapes import Action

    return {
        "people": (
            "faces in the pictures, grouped into people",
            {
                "list": Action(
                    "", "the people seen in two pictures or more, the most seen first, with their keys", _cli(_list)
                ),
                "name": Action("KEY NAME...", "name a person (its key from list); prints its lasting key", _cli(_name)),
                "merge": Action("KEY KEY...", "several people as one, the first's name kept", _cli(_merge)),
                "hide": Action("KEY", "list a person under Hidden", _cli(_hide(True))),
                "show": Action("KEY", "list a hidden person again", _cli(_hide(False))),
                "faces": Action(
                    "KEY [--limit N]",
                    "one person's faces, the largest first: each one's picture and number, and its message",
                    _cli(_faces),
                ),
                "move": Action(
                    "SHA N --to KEY | --out", "a face with another person, or out of its own (Not them)", _cli(_move)
                ),
            },
        )
    }


SECTION = (
    "🧑",
    "People",
    "Faces in the stored pictures, grouped into people you can name, merge and split. Everything stays on this PC.",
    True,
)
DECLARES = {
    "faces.enabled": dict(
        label="Find people in pictures",
        kind="bool",
        help="Faces are found in every stored picture and grouped into people (the People page, in the menu). "
        "Faces are biometric data: they are found on this PC and never sent anywhere. Needs the Faces models "
        "(Data and models, 59 MB).",
        applies="sync",
    ),
    "faces.same_person": dict(
        label="Grouped as one person from",
        kind="float",
        min=0.2,
        max=0.9,
        step=0.05,
        help="How alike two faces are to be grouped as one person (0.45: fewer wrong ones, more groups to merge by "
        "hand). A change groups every face again; your names, merges and moves stay.",
        applies="sync",
    ),
    "faces.min_face": dict(
        label="Smallest face",
        kind="int",
        min=16,
        max=200,
        unit="pixels",
        advanced=True,
        help="Smaller faces are passed over: too small to tell people apart.",
        applies="sync",
    ),
    "faces.threads": dict(
        label="Processor threads",
        kind="int",
        min=1,
        max=32,
        unit="threads",
        advanced=True,
        help="More finds faces faster and leaves less for the rest.",
        applies="sync",
    ),
}

registry.register(
    registry.Plugin(
        name="people",
        title="People",
        resources="web",
        contributes={
            "kept.offer": (
                registry.Offer(
                    "faces.enabled",
                    "Find people in pictures",
                    "Faces in your photos grouped into people you can name, then find everyone's pictures in one "
                    "place. Faces are biometric data: they are found on this PC and never sent anywhere.",
                    ("faces",),
                ),
            ),
            "kept.commands": (_command_tree(),),
            "kept.routes": (
                {
                    "GET /api/people": overview,
                    "GET /api/people/person": person,
                    "POST /api/people/name": rename,
                    "POST /api/people/hide": hide,
                    "POST /api/people/merge": merge,
                    "POST /api/people/move": move,
                },
            ),
            "kept.pages": (
                {
                    "/people": registry.Page(
                        "People", "🧑 People", "faces in the pictures, grouped into people", "kept-people", "people.js"
                    )
                },
            ),
            "kept.settings": (
                registry.SettingsSection(
                    key="faces", section=SECTION, declares=DECLARES, defaults=FacesSettings, parse=parse_settings
                ),
            ),
            "kept.health": (health,),
            "kept.dataflow": (registry.Dataflow(accepts=people.FacesStep.accepts, produces=people.FacesStep.produces),),
            "kept.tables": (
                registry.Tables(
                    names=("faces", "faces_read", "faces_meta", "overlay_people", "overlay_face_people"),
                    schema=people.SCHEMA,
                    file=people.FILE,
                ),
            ),
            "kept.steps": (_steps,),
            "kept.models": (FACES,),
            "kept.components": (
                components.Component(
                    "people",
                    "Finding people",
                    conditions=tuple(c.id for c in CONDITIONS),
                    step=people.FacesStep.name,
                    what=people.FacesStep.doctor,
                    unit="picture",
                ),
            ),
        },
        services={
            components.SERVICE: tuple(components.condition(c) for c in CONDITIONS),
            "statistics-counts": registry.Service(people.counts),  # Statistics' "made from them" (D261, Q117)
        },
    )
)
