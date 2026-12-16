"""Telegram as a module (D101): the source of the messages and their files. Today its manifest declares its engine
among the voice transcript sources (Telegram's own transcript); the sync, the downloads and the captures move behind
it in the rest of D101's step 4."""

from kept.core import registry
from kept.steps.modules import Limit, Module

ENGINES = (
    Module("transcripts.voice_sources", "telegram", "Telegram",
           lambda s, live: {"state": "ok", "detail": "asked during a sync, through the Telegram session (Premium, "
                                                      "or the weekly free tries)"}, {"source:telegram": Limit(1)}),
)

registry.register(registry.Manifest(
    name="telegram", title="Telegram",
    produces=("message:", "file:", "text:transcript"),
    engines=ENGINES,
))
