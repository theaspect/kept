"""A mirror's Test on the settings page (D088), like the OCR engines' Test: Telegram is asked for the mirror's preview of
up to SAMPLES links from the user's own archive (or of one link pasted on the page), and the page shows what came
back for each: the kind of media, its size, the title and caption, a tiny picture. It borrows Telegram's session as
the login on the Secrets page does (`jobs.HELD_HERE`): refused while a run holds it."""

import logging
import threading
import time
from typing import Any
from urllib.parse import urlsplit

from kept.core import settings as settings_file, units, urls
from kept.core.settings import KNOWN_MIRRORS, MirrorRule

log = logging.getLogger("kept.mirror_check")
RESOURCE = "source:telegram"
SAMPLES = 3
WAIT_SECONDS = 150          # Telegram gives up on a site after about 120 s
_guard = threading.Lock()


def rule_named(name: str) -> MirrorRule | None:
    """A rule of the user's list, else one of the known mirrors, by its name."""
    for rule in (*settings_file.load().links.mirrors, *(known.rule for known in KNOWN_MIRRORS)):
        if rule.name == name:
            return rule
    return None


def sample_links(db, rule: MirrorRule, count: int = SAMPLES) -> list[str]:
    """The newest links of the archive that the rule matches, clean, each once."""
    from kept.sources.telegram import links
    found: list[str] = []
    for (url,) in db.execute("SELECT source_url FROM link_captures WHERE source_url IS NOT NULL GROUP BY source_url "
                             "ORDER BY max(id) DESC LIMIT 20000"):
        clean = urls.clean_url(url)
        if clean not in found and urls.mirrors_of(clean, (rule,)):
            found.append(clean)
            if len(found) >= count:
                break
    return found


def _length(seconds: int) -> str:
    """A video's length: "45 s", "1 min 31 s", "1 h 2 min"."""
    minutes, rest = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min {rest} s" if minutes else f"{rest} s"


def describe(preview: dict[str, Any]) -> dict[str, Any]:
    """What a preview carries, in words, with its tiny picture (a data: URL) when it has one."""
    kind = preview.get("type") or {}
    video = kind.get("video") or kind.get("animation")
    document = kind.get("document")
    photo = kind.get("photo")
    if video:
        file = video.get("video") or video.get("animation") or {}
        size = file.get("size") or file.get("expected_size") or 0
        what = (f"a video, {_length(video.get('duration') or 0)}, {video.get('width')}×{video.get('height')}"
                + (f", {units.size(size)}" if size else ""))
        thumb = video.get("minithumbnail")
    elif document and str(document.get("mime_type") or "").startswith("image/"):
        size = (document.get("document") or {}).get("size") or 0
        what = "the picture as a file" + (f", {units.size(size)}" if size else "")
        thumb = document.get("minithumbnail")
    elif document:
        what = f"a file ({document.get('mime_type') or 'unknown kind'})"
        thumb = document.get("minithumbnail")
    elif photo:
        sizes = photo.get("sizes") or []
        best = max(sizes, key=lambda s: s.get("width", 0) * s.get("height", 0), default={})
        what = f"a picture, {best.get('width')}×{best.get('height')}" if best else "a picture"
        thumb = photo.get("minithumbnail")
    else:
        what = "a page with no media"
        thumb = None
    title = str(preview.get("title") or "")
    caption = str((preview.get("description") or {}).get("text") or "")
    words = ", ".join(part for part in (f"a title" if title else "", "a caption" if caption else "") if part)
    return {"what": what + (f", with {words}" if words else ", no text"), "title": title, "caption": caption[:300],
            "site": str(preview.get("site_name") or ""),
            "thumb": f"data:image/jpeg;base64,{thumb['data']}" if thumb and thumb.get("data") else ""}


def _busy(db) -> str:
    from kept.runs import jobs
    if RESOURCE in jobs.HELD_HERE:
        return f"{jobs.HELD_HERE[RESOURCE]} holds Telegram's session: try again when it is done"
    for row in jobs.running(db):
        job = jobs.JOBS.get(row["job"])
        if job and RESOURCE in job.holds:
            return f"run {row['id']} ({job.title}) holds Telegram's session: try again when it ends, or stop it"
    return ""


def check(db, name: str, url: str = "", ask=None) -> dict[str, Any]:
    """{state, detail, samples: [{link, mirror, state, what, title, caption, site, thumb, seconds}]}. `ask` (tests):
    a function (mirror URL) -> preview, raising on Telegram's error, instead of a real session."""
    from kept.sources.telegram import links
    rule = rule_named(name)
    if rule is None:
        return {"state": "warn", "detail": f"no mirror named {name!r} (save the list first)"}
    picked = [urls.clean_url(url.strip())] if url.strip() else sample_links(db, rule)
    if not picked:
        return {"state": "off", "detail": f"no link in your archive matches {rule.name} yet: paste one above and "
                                          f"press Test"}
    pairs = [(link, mirror) for link in picked for _, mirror in urls.mirrors_of(link, (rule,))]
    if not pairs:
        return {"state": "warn", "detail": f"{picked[0]} does not match {rule.name}'s pattern"}
    if ask is not None:
        return _ask_each(rule, pairs, ask)
    if not _guard.acquire(blocking=False):
        return {"state": "warn", "detail": "another Test is asking Telegram: wait for it"}
    try:
        if why := _busy(db):
            return {"state": "warn", "detail": why}
        return _with_session(rule, pairs)
    finally:
        _guard.release()


def _with_session(rule: MirrorRule, pairs: list[tuple[str, str]]) -> dict[str, Any]:
    from kept.keys import vault
    from kept.runs import jobs
    from kept.sources.telegram import session
    store = vault.VAULT
    if not store.is_open():
        return {"state": "warn", "detail": "unlock the secret store first (Secrets page)"}
    if not vault.has_telegram_keys(store):
        return {"state": "warn", "detail": "connect Telegram first (Secrets page)"}
    jobs.HELD_HERE[RESOURCE] = "a mirror Test on the settings page"
    try:
        td = session.open_session(interactive=False, secrets=vault.telegram_secrets(store))
    except session.LoginRequired:
        jobs.HELD_HERE.pop(RESOURCE, None)
        return {"state": "warn", "detail": "log in to Telegram first (Secrets page)"}
    except Exception as e:  # noqa: BLE001 (any failure to open is the Test's answer)
        jobs.HELD_HERE.pop(RESOURCE, None)
        log.warning("mirror test: the session did not open: %s", e)
        return {"state": "warn", "detail": f"Telegram's session did not open: {e}"}
    try:
        def ask(mirror: str) -> dict[str, Any]:
            length = len(mirror.encode("utf-16-le")) // 2
            text = {"@type": "formattedText", "text": mirror, "entities": [
                {"@type": "textEntity", "offset": 0, "length": length, "type": {"@type": "textEntityTypeUrl"}}]}
            return td.request({"@type": "getLinkPreview", "text": text, "link_preview_options": None},
                              timeout=WAIT_SECONDS, expected_errors=frozenset({400, 404, 500}))
        return _ask_each(rule, pairs, ask)
    finally:
        session.close(td)
        jobs.HELD_HERE.pop(RESOURCE, None)


def _ask_each(rule: MirrorRule, pairs: list[tuple[str, str]], ask) -> dict[str, Any]:
    samples = []
    for link, mirror in pairs:
        started = time.monotonic()
        try:
            found = {"state": "ok", **describe(ask(mirror))}
        except Exception as e:  # noqa: BLE001 (Telegram's error is the sample's answer)
            message = getattr(e, "message", "") or str(e)
            found = {"state": "warn", "what": "nothing: " + ("the site does not answer Telegram" if "timeout" in
                                                              message.lower() else f"Telegram says {message}")}
        samples.append({"link": link, "mirror": mirror, "seconds": round(time.monotonic() - started, 1), **found})
        if "does not answer" in found["what"]:
            break  # a site that does not answer costs two minutes a link: one is enough to know
    good = sum(s["state"] == "ok" for s in samples)
    host = urlsplit(pairs[0][1]).hostname or rule.mirror
    detail = (f"{host} gave Telegram a preview for {good} of {units.count(len(samples), 'link')}" if good else
              f"{host} gave Telegram nothing for {units.count(len(samples), 'link')}")
    return {"state": "ok" if good else "warn", "detail": detail, "samples": samples}
