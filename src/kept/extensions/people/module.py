"""People as a module of its own (D144; the user: "identify person faces like Synology does, so I could merge photos
into one person or extract"): its settings ([faces], off until the user turns it on: faces are biometric data), its
step (faces found and grouped, on the processor), its page (/people), its routes and its tables. Nothing it does
leaves this PC; ONNX Runtime's telemetry is off (onnx.py)."""

import logging
from dataclasses import dataclass
from typing import Any

from kept.core import registry
from kept.extensions.people import people

log = logging.getLogger("kept.people")


@dataclass(frozen=True)
class FacesSettings:
    """People (people.py)."""
    enabled: bool = False      # faces are found only once the user turns it on
    same_person: float = 0.45  # how alike two faces' fingerprints are to be grouped as one person (cosine)
    min_face: int = 40         # smaller faces (pixels, the picture decoded to 1280 at most) are passed over
    threads: int = 2           # the processor's threads it uses


def parse_settings(values: dict[str, Any]) -> FacesSettings:
    d = FacesSettings()
    return FacesSettings(enabled=bool(values.get("enabled", d.enabled)),
                         same_person=min(0.9, max(0.2, float(values.get("same_person", d.same_person)))),
                         min_face=max(16, int(values.get("min_face", d.min_face))),
                         threads=max(1, int(values.get("threads", d.threads))))


def make_engine(settings):
    """The faces engine with the downloaded models, or faces.Unavailable saying what is missing."""
    from kept.extensions.people import faces
    from kept.steps import models
    detector, recognizer, runtime = (f.path() for f in models.MODELS["faces"].files)
    return faces.Engine(runtime, detector, recognizer, settings.faces.threads, min_face=settings.faces.min_face)


def _steps(settings, chat_id: int | None = None, label: str = "") -> list:
    if not settings.faces.enabled:
        return []
    from kept.extensions.people import faces
    try:
        engine = make_engine(settings)
    except faces.Unavailable as e:
        log.warning("finding people cannot run here: %s", e)
        return []
    return [people.FacesStep(engine, settings.faces.same_person, chat_id)]


def health(current) -> list[dict]:
    """This PC, for people: the models, ONNX Runtime and the picture decoder."""
    if not current.faces.enabled:
        return [{"what": "People (faces)", "state": "off", "detail": "off: Settings > People turns it on"}]
    from kept.extensions.people import faces
    try:
        make_engine(current).close()
    except faces.Unavailable as e:
        return [{"what": "People (faces)", "state": "warn", "detail": str(e)}]
    return [{"what": "People (faces)", "state": "ok", "detail": "YuNet and SFace on ONNX Runtime, on the processor"}]


def _settings():
    from kept.core import settings
    return settings.load()


def overview(db, request: dict[str, Any]) -> dict[str, Any]:
    return people.overview(db, _settings())


def person(db, request: dict[str, Any]) -> dict[str, Any]:
    return people.person_view(db, str(request.get("key") or ""))


def _key(request: dict[str, Any], field: str = "key") -> str:
    key = str(request.get(field) or "")
    if not key or len(key) > 40 or not key[0] in "pgf":
        raise registry.Refused("which person?")
    return key


def rename(db, request: dict[str, Any]) -> dict[str, Any]:
    return {"key": people.name(db, _key(request), str(request.get("name") or ""))}


def hide(db, request: dict[str, Any]) -> dict[str, Any]:
    return {"key": people.hide(db, _key(request), bool(request.get("hidden")))}


def merge(db, request: dict[str, Any]) -> dict[str, Any]:
    keys = [str(k) for k in request.get("keys") or []][:500]
    if len(keys) < 2:
        raise registry.Refused("choose two people or more")
    for key in keys:
        _key({"key": key})
    return {"key": people.merge(db, keys, _key(request, "into"))}


def move(db, request: dict[str, Any]) -> dict[str, Any]:
    sha, n = str(request.get("sha") or ""), request.get("n")
    if len(sha) != 64 or not isinstance(n, int):
        raise registry.Refused("which face?")
    to = request.get("to")
    return {"key": people.move(db, sha, n, _key(request, "to") if to else None)}


SECTION = ("🧑", "People", "Faces in the stored pictures, grouped into people you can name, merge and split. "
                           "Everything stays on this PC.", True)
DECLARES = {
    "faces.enabled": dict(
        label="Find people in pictures", kind="bool",
        help="Faces are found in every stored picture and grouped into people (the People page, in the menu). "
             "Faces are biometric data: they are found on this PC and never sent anywhere. Needs the Faces models "
             "(Data and models, 59 MB).", applies="sync"),
    "faces.same_person": dict(
        label="Grouped as one person from", kind="float", min=0.2, max=0.9, step=0.05,
        help="How alike two faces are to be grouped as one person (0.45: fewer wrong ones, more groups to merge by "
             "hand). A change groups every face again; your names, merges and moves stay.", applies="sync"),
    "faces.min_face": dict(
        label="Smallest face", kind="int", min=16, max=200, unit="pixels", advanced=True,
        help="Smaller faces are passed over: too small to tell people apart.", applies="sync"),
    "faces.threads": dict(
        label="Processor threads", kind="int", min=1, max=32, unit="threads", advanced=True,
        help="More finds faces faster and leaves less for the rest.", applies="sync"),
}

registry.register(registry.Manifest(
    name="people", title="People", accepts=people.FacesStep.accepts, produces=people.FacesStep.produces,
    settings="faces", section=SECTION, declares=DECLARES, settings_type=FacesSettings, parse=parse_settings,
    health=health, tables=("faces", "faces_read", "faces_meta", "overlay_people", "overlay_face_people"),
    schema=people.SCHEMA, steps=_steps,
    routes={"GET /api/people": overview, "GET /api/people/person": person, "POST /api/people/name": rename,
            "POST /api/people/hide": hide, "POST /api/people/merge": merge, "POST /api/people/move": move},
    pages={"/people": registry.Page("People", "🧑 People", "faces in the pictures, grouped into people",
                                    "kept-people", "people.js")},
    static="web",
))
