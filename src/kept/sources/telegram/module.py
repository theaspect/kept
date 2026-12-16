"""Telegram as a module (D101): the source of the messages and their files. Its manifest declares its engine among
the voice transcript sources (Telegram's own transcript) and what only it can read in its messages (store/items.py
asks: their files, links, forward origin, a file role's name, a person's name); the sync, the downloads and the
captures move behind it in the rest of D101's step 4."""

from kept.core import registry
from kept.sources.telegram import background, files, links, origins, people, tdjson
from kept.steps.modules import Limit, Module

ENGINES = (
    Module("transcripts.voice_sources", "telegram", "Telegram",
           lambda s, live: {"state": "ok", "detail": "asked during a sync, through the Telegram session (Premium, "
                                                      "or the weekly free tries)"}, {"source:telegram": Limit(1)}),
)

registry.register(registry.Manifest(
    name="telegram", title="Telegram",
    produces=("message:", "file:", "text:transcript"),
    publishes=("files-in", "files-of-message", "file-role", "links-of-message", "origin-of-message", "person-name",
               "links-never-asked", "sync-and-capture", "formats", "link-preview"),
    engines=ENGINES,
    services={"files-in": files.files_in, "files-of-message": files.files_of, "file-role": files.describe_role,
              "links-of-message": links.urls_of, "origin-of-message": origins.origin_of,
              "person-name": people.display_name, "links-never-asked": links.never_asked,
              "sync-and-capture": background.sync_and_capture,
              "formats": lambda: {"tdlib": tdjson.version()},
              "link-preview": links.preview_of},  # Telegram's preview of any address (X asks it of FxEmbed's)  # its database's format: TDLib's version
))
