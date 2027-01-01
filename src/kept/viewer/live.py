"""The pages' event stream (/api/events, Q316, D262): Server-Sent Events, one per browser (a tab holds it and passes
the events to the others, events.js). Each stream gets what serve's event reader hands on; a page coming back after a
break names the last event it had, and gets what it missed, or, when those are trimmed already, a gap (it reads
everything again). A page only listens: what it changes goes by POST."""

import contextlib
import json
import logging
import queue
import threading
from typing import Any

import plugpoints
from kept.core import events

log = logging.getLogger(__name__)

PING_SECONDS = 15  # a comment this often: a closed page is noticed, and no proxy closes a quiet stream
QUEUE = 1000  # events waiting for one page; a page that far behind is dropped and comes back asking from its last
HELLO, GAP = "kept/events/hello", "kept/events/gap"

STOPPING = threading.Event()  # serve stopping: every stream ends
_streams: set["Stream"] = set()
_guard = threading.Lock()
_unsubscribe = None


class Stream:
    def __init__(self) -> None:
        self.waiting: queue.Queue[plugpoints.Event | None] = queue.Queue(QUEUE)
        self.dropped = False


def _hand_on(event: plugpoints.Event) -> None:
    with _guard:
        streams = list(_streams)
    for stream in streams:
        try:
            stream.waiting.put_nowait(event)
        except queue.Full:  # the page reads no more: it is dropped, and its browser comes back asking from its last
            stream.dropped = True
            with _guard:
                _streams.discard(stream)


def start() -> events.Reader:
    """In serve: the event reader, and the streams subscribed to everything it hands on."""
    global _unsubscribe
    STOPPING.clear()
    if _unsubscribe is None:
        _unsubscribe = events.EVENTS.subscribe("*", _hand_on)
    reader = events.Reader()
    reader.start()
    return reader


def stop(reader: events.Reader | None) -> None:
    global _unsubscribe
    STOPPING.set()
    with _guard:
        streams = list(_streams)
    for stream in streams:  # each wakes at once; a full one sees STOPPING at its next event or ping
        with contextlib.suppress(queue.Full):
            stream.waiting.put_nowait(None)
    if reader is not None:
        reader.stop()
    if _unsubscribe is not None:
        _unsubscribe()
        _unsubscribe = None


def said(event: plugpoints.Event) -> bytes:
    """One event as the stream says it: its number as the id, its topic, properties and time as the data."""
    properties = {k: v for k, v in event.properties.items() if k not in (events.ID, events.AT)}
    data = {"topic": event.topic, "properties": properties, "at": event.properties.get(events.AT, "")}
    return f"id: {event.properties.get(events.ID, 0)}\ndata: {json.dumps(data)}\n\n".encode()


def _marker(topic: str, number: int) -> plugpoints.Event:
    return plugpoints.Event(topic, {events.ID: number})


def opening(after: int | None) -> tuple[list[plugpoints.Event], int]:
    """What a page is told first, and the last number it covers: without a last event, where the stream stands
    (hello); with one, what it missed, or a gap when the oldest kept is past it."""
    oldest, given = events.bounds()
    if after is None or after > given:  # a page new, or from before the file was made anew
        return [_marker(HELLO, given)], given
    if oldest and after + 1 < oldest:
        return [_marker(GAP, given)], given
    missed = events.since(after, limit=events.BATCH)
    if len(missed) == events.BATCH:  # too far behind to catch up by events
        return [_marker(GAP, given)], given
    return missed, max([after, *(e.properties[events.ID] for e in missed)])


def serve(write: Any, after: int | None) -> None:
    """Write the stream until the page leaves or serve stops. `write(bytes)` raises when the page has gone."""
    stream = Stream()
    with _guard:
        _streams.add(stream)  # before reading what was missed: nothing falls between the two
    try:
        first, covered = opening(after)
        write(b"retry: 3000\n\n" + b"".join(said(e) for e in first))
        while not STOPPING.is_set() and not stream.dropped:
            try:
                event = stream.waiting.get(timeout=PING_SECONDS)
            except queue.Empty:
                write(b": ping\n\n")
                continue
            if event is None:
                break
            if event.properties.get(events.ID, 0) <= covered:
                continue  # already told while catching up
            write(said(event))
    finally:
        with _guard:
            _streams.discard(stream)
