"""Telegram as a module (D101): the source of the messages and their files. Its manifest declares its engine among
the voice transcript sources (Telegram's own transcript), what only it can read in its messages (store/items.py
asks: their files, links, forward origin, a file role's name, a person's name), the background run's sync, its
commands (`kept telegram ...`) and its routes in the viewer (the login, a mirror's Test)."""

from kept.core import registry, space
from kept.core.settings import LoggingSettings
from kept.sources.telegram import (
    background,
    captured,
    card,
    commands,
    copies,
    files,
    instant_view,
    links,
    origins,
    pages,
    people,
    raw_messages,
    tdjson,
    translatable,
)
from kept.steps.modules import Limit, Module

ENGINES = (
    Module(
        "transcripts.voice_sources",
        "telegram",
        "Telegram",
        lambda s, live: {
            "state": "ok",
            "detail": "asked during a sync, through the Telegram session (Premium, or the weekly free tries)",
        },
        {"source:telegram": Limit(1, most=1)},
    ),  # TDLib's database opens once
)


def _logging(log_settings: LoggingSettings) -> None:
    """Full (redacted) TDLib payloads in the log, when the log's settings ask (logging.payloads)."""
    tdjson.LOG_PAYLOADS = log_settings.payloads


from kept.core.shapes import Job, Param  # noqa: E402  (jobs reads the modules only when asked)

# its mark on a chat's picture (Archive.avatar_marked, D217)
PLANE = (
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#fff" d="M4.6 11.4 18.3 6.1c.6-.2 1.2.2 1 1l-2.3 '
    '10.9c-.2.8-.7 1-1.4.6l-3.5-2.6-1.7 1.6c-.2.2-.4.3-.7.3l.2-3.6 6.5-5.9c.3-.3-.1-.4-.4-.2l-8 5-3.5-1.1c-.8-.2-.8-.8.1-1.1z"/>'
    "</svg>"
)


registry.register(
    registry.Plugin(
        name="telegram",
        title="Telegram",
        # D217
        resources="web",
        contributes={
            "kept.card-parts": ("card-parts.js",),
            "kept.stages": (  # its three tracks' circles (D212); links their own, beside the reading (Q103)
                registry.Stage("reading messages", "💬", "Messages", 10),
                registry.Stage("checking links", "🔗", "Links", 20),
                # crossed out with why while the disk is at its floor (Q294)
                registry.Stage("downloading files", "⬇", "Files", 30, held=lambda s, chosen: space.short_of(0, s)),
            ),
            "kept.chats": (
                registry.ChatSource(synced=True, live="syncing now", mark=("source-telegram", "Telegram", PLANE)),
            ),
            "kept.commands": (commands.GROUPS,),
            "kept.routes": (pages.ROUTES,),
            "kept.dataflow": (
                registry.Dataflow(
                    produces=("message:", "file:", "text:transcript"),
                    publishes=(
                        "files-in",
                        "files-of-message",
                        "file-role",
                        "links-of-message",
                        "followed-links",
                        "origin-of-message",
                        "person-name",
                        "links-never-asked",
                        "sync-and-capture",
                        "formats",
                        "link-preview",
                        "mirror-check",
                        "sign-in-state",
                        "logging",
                        "item-of-message",
                        "card-body",
                        "card-preview",
                        "version-change",
                        "state-numbers",
                        "web-link",
                        "instant-view-html",
                        "capture-parts",
                        "picture-preview",
                        "index-text",
                        "chat-link",
                        "public-link",
                        "translatable",
                        "previews-of-messages",
                        "article-texts",
                    ),
                ),
            ),
            "kept.engines": ENGINES,
            "kept.settings": (
                registry.SettingsSection(
                    key="copies",
                    section=copies.SECTION,
                    declares=copies.DECLARES,
                    defaults=copies.CopiesSettings,
                    parse=copies.parse_settings,
                ),
            ),
            "kept.jobs": (
                Job(
                    "article-again",
                    "Look at an article again",
                    "Ask Telegram for an archived Instant View again: an "
                    "article edited since is kept as a new version beside the old one (Q133).",
                    ("telegram", "article-again"),
                    (Param("capture", "Instant View", "int", "its number: the article's page is /iv/N"),),
                    holds=("source:telegram",),
                ),
                Job(
                    "relink",
                    "Relink your messages",
                    "Clean the links in your own messages that Telegram lets you edit: share trackers removed (utm_, "
                    "si=, x.com's ?t=…&s=…), links to X posts moved to fixupx.com. Without a choice a dry run: the "
                    "plan, per chat, from the archive alone. Apply edits the planned messages in Telegram, slowly, each "
                    "one checked first and tagged relinked; Undo puts them back (D229).",
                    ("telegram", "relink"),
                    (
                        Param("apply", "Apply the plan", "flag", "edit the planned messages in Telegram"),
                        Param("undo", "Undo", "flag", "put every relinked message back as it was"),
                        Param(
                            "limit",
                            "At most",
                            "int",
                            "messages in this run, to try it on a few (5, say); empty: all. The rest waits for a "
                            "later run",
                        ),
                    ),
                    holds=("source:telegram",),
                ),
                Job(
                    "copies",
                    "Remove copies",
                    "Remove from Telegram the copies of what is in a primary chat (Settings, Copies in Telegram: its "
                    "sets, each a primary chat and the chats to clean), once every chat of the set is read whole. "
                    "Without a choice a dry run: the plan, per chat, from the archive alone, and the copies in other "
                    "chats as suggestions. Apply removes the planned copies, each checked first, in batches; kept "
                    "keeps them, collapsed, and is:deleted finds them (D258). There is no undo.",
                    ("telegram", "copies"),
                    (
                        Param("apply", "Apply the plan", "flag", "remove the planned copies from Telegram"),
                        Param("set", "Set", "text", "its name; empty: every set"),
                        Param(
                            "limit",
                            "At most",
                            "int",
                            "messages in this run, to try it on a few (5, say); empty: all. The rest waits for a "
                            "later run",
                        ),
                    ),
                    holds=("source:telegram",),
                ),
                Job(
                    "pictures",
                    "Check the pictures",
                    "Download the pictures of chats and people again and replace the "
                    "ones that were another file's (possible for a picture kept before 2026-12-20). About 10 KB each, paced like any request; stopped, the next run "
                    "goes on where it left.",
                    ("telegram", "pictures"),
                    holds=("source:telegram",),
                ),
            ),
        },
        services={
            "files-in": registry.Service(files.files_in),
            "files-of-message": registry.Service(files.files_of),
            "file-role": registry.Service(files.describe_role),
            "links-of-message": registry.Service(links.urls_of),
            "followed-links": registry.Service(links.followed),
            "origin-of-message": registry.Service(origins.origin_of),
            "person-name": registry.Service(people.display_name),
            "links-never-asked": registry.Service(links.never_asked),
            "sync-and-capture": registry.Service(background.sync_and_capture),
            "formats": registry.Service(lambda: {"tdlib": tdjson.version()}),  # its database's format: TDLib's version
            "link-preview": registry.Service(
                links.preview_of
            ),  # Telegram's preview of any address (X asks it of FxEmbed's)
            "mirror-check": registry.Service(
                lambda db, name, url="": pages.mirror_test(db, {"name": name, "url": url})
            ),
            "sign-in-state": registry.Service(pages.sign_in_state),  # the setup guide's Telegram step
            "logging": registry.Service(_logging),
            "item-of-message": registry.Service(card.item_of),
            "card-body": registry.Service(card.body),
            "card-preview": registry.Service(card.preview),
            "version-change": registry.Service(card.version_change),
            "state-numbers": registry.Service(card.numbers_of),
            "web-link": registry.Service(card.web_link),
            "message-link": registry.Service(card.message_link),
            "instant-view-html": registry.Service(instant_view.page_html),
            "capture-parts": registry.Service(captured.capture_parts),
            "picture-preview": registry.Service(card.picture_preview),
            "index-text": registry.Service(raw_messages.search_text),
            "chat-link": registry.Service(card.chat_link),
            "public-link": registry.Service(card.public_link),  # a public post's address (D200)
            # its link previews' titles and descriptions, to translate and as translated tabs (45-TRANSLATION, 3b)
            "translatable": (
                registry.Service(translatable.previews, properties={"supplies": "link previews"}),
                registry.Service(
                    translatable.articles, properties={"supplies": "articles", "asked": True, "searchable": False}
                ),  # translated only when asked (Q291); not in the word index, as the articles' own words are not
            ),
            "article-texts": registry.Service(translatable.article_texts),
            "previews-of-messages": registry.Service(translatable.previews_of_messages),
        },  # where Telegram opens a chat (the home page's ↗, D173)
    )
)
