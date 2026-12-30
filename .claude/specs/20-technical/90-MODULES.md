# Modules: a lean core, and everything else contributed

**Status: draft (D101, Q116, 2026-12-16).** The user: "our core should be lean. Each module registers what types it
provides and what types it consumes [...] so each module is self contained and the core knows nothing about specific
implementations. It reminds me of the Eclipse platform." Then: "three different things: services consume, services
publish, data accept and result produce"; "also modules publish settings"; "and you dynamically render it"; "the LLM
will accept text and produce search results, storing should be encapsulated in the module". Nothing here is built
yet; the order of the move is at the end. The data the modules exchange are the neutral layer's kinds
([30-DATA-MODEL](30-DATA-MODEL.md), D060): this page is who makes and uses them.

## The core

The core knows shapes, never implementations:
- **the type catalog** (below), and the **registry** of modules and what each declares;
- **the scheduler** (today's runner, [40-RUNNER](40-RUNNER.md), D061, D089): it matches data waiting for work with the
  modules that accept its type, within each module's declared limits (GPU, a host's pace), and records provenance;
- **identity and provenance**: stable ids (D060) and, for every result, what produced it (`module@version`, the
  engine and model), from which input, when; every module's result is kept, the best chosen per kind (D090);
- **the layering of settings** (defaults < settings file < the page's changes, Q45), whatever the settings are;
- **the surfaces' frames**: the viewer's pages, the `kept` command tree, each drawing what modules
  publish (below), and what the core and the store compute; neither takes anything from the other (D162). The
  layers and the tests that keep them: DEVELOPMENT.md, "The lean core".

## A module's manifest: four parts

1. **Publishes services:** calls others can make on it, answered at once. A search provider ("a query in, hits
   out"), "the text read in this file", "this chat's list", a card part (its piece of a message's view model, D100),
   commands, pages, Doctor findings ("what is missing here"), a health check ("can I run on this PC, and what fixes it",
   D068) and a Test.
2. **Consumes services:** what it calls on others; these are its dependencies, found through the registry by what
   they publish, never by name of implementation (the secret store, the throttle, the proxy, search, the message
   store).
3. **Accepts data, produces results:** its work, queued and run by the scheduler. Whisper accepts audio and video
   files and produces transcripts; the vision model accepts pictures and produces the text in them and a summary;
   a source accepts nothing and produces items, attachments and captures. Each result carries its provenance.
4. **Publishes settings:** each setting's name, kind (switch, number, choice, ordered list, an editor of its own),
   default, help, checks, and whether a chat can override it (D080).

**Storage is the module's own.** What it keeps to do its work (the embedding model's vectors, the word index, a
source's raw records and cursors) is reached only through the services it publishes; no other module reads its
tables. Where it lives is Q117 (below).

**Everything published is drawn dynamically:** the settings page builds a section per module from the declared
settings (it already draws from a catalog, `/api/settings`); the command tree and its help come from the commands
modules publish; a card picks a renderer by part type (D100); the Doctor and This PC list the findings and checks they
are given; the top bar links the pages modules register. A new module shows up everywhere without a change to the
core or the UI; a removed one disappears.

In Eclipse's terms (and plugpoints', D218: points declared by their consumers, plug-ins contributing by id): publishing and consuming services is OSGi's service registry; a module is a bundle (here a
Python package with its manifest); accepting and producing data is a dataflow the scheduler runs, closer to a
pipeline than to an extension point. kept's own "extension points" (D068: an ordered list on the settings page, like
"video transcript sources") become the modules accepting the same type, in the order the user sets.

## The type catalog (first draft)

Data types are open strings, a family and a kind, matched by prefix: a module accepting `file:` gets every file.

| Family | Kinds (examples) | From D060 |
| --- | --- | --- |
| `item` | message, post, email, time-entry, note, picture | items, versions, states, events |
| `file` | `file:image`, `file:video`, `file:audio`, `file:document` (by MIME family) | attachments, media |
| `link` | a URL in an item | links, item_links |
| `capture` | `capture:preview`, `capture:instant-view`, `capture:mirror`, `capture:thread`, `capture:post` | captures |
| `text` | `text:item`, `text:ocr`, `text:transcript`, `text:summary`, `text:page`, `text:caption` | documents |
| `annotation` | `annotation:tag`, `annotation:topic`, `annotation:relation` (suggested or accepted) | annotations, relations |
| `hits` | the answer of a search provider: ids, ranks, snippets | (a service's answer, not stored) |

Service interfaces are named the same way: `search` (query → hits), `card-part:<type>`, `command:<group>`, `page:<path>`,
`setting`, `finding`, `check`, `secret-store`, `throttle`, `fetch` (a page or a file through the proxy).

## Today's code as modules

| Module | Accepts → produces | Publishes | Consumes |
| --- | --- | --- | --- |
| Telegram (source) | → item, file, capture:preview, capture:instant-view, capture:post | chat list, sync, login, `kept telegram`, its card parts (forwards, replies), its settings (sync mode, re-read days, mirrors, throttle) | secret store, throttle, proxy, scheduler |
| X (FxEmbed) | link → capture:thread, capture:caption | its card parts (the thread box) | fetch, throttle |
| Word index | text:* → (its FTS tables) | `search` (by words) | |
| Embedding model | text:* → (its vectors) | `search` (by meaning), "neighbours of an item" | GPU lease |
| OCR: vision model, Windows OCR | file:image, file:video → text:ocr, text:summary | "text read in a file", card part, Test, settings | GPU lease |
| Whisper | file:video, file:audio → text:transcript | card part, Test, settings | GPU lease |
| Doctor | | `page:/doctor`, `kept doctor` | every module's findings |
| Notebooks (idea, 30-TODO) | | pages, card part ("in notebook...") | search, message store |
| Compare a folder (extension, D116) | → (its `folder_files`) | `page:/compare`, `kept folder compare`, the job `folder-compare` | message store, picture fingerprints |
| Limits (core, D118) | | `limits.take`, `holders`, `slots` | every module's declared `limits` |
| Proposed groups (idea) | text:* → annotation:relation (suggested) | | the embedding model's neighbours |

Search, then, is the fusion of whatever `search` providers are registered (today `smart.find` fuses words and
meaning by rank): filters narrow the candidates first, the providers rank within them.

## Where a module's storage lives (Q117: the shared databases)

**Decided (the user, 2026-12-16: "use shared db"): (a).** A module's tables are its own, named by it, in the shared
databases (`archive.sqlite`, `derived.sqlite`, `media.sqlite`, by what they hold, D066); only its services reach them.
The options weighed:

- **(a) Its own tables in the shared databases**, named by the module (`whisper_*`, `vectors_*`), reached only
  through its services: one file to back up, and a query that must cross modules (search's filters on tags, files and
  dates) can still be one fast SQLite query inside the core's search service.
- **(b) A database file per module:** a module removed takes its file with it, but queries across modules become
  calls and merges in Python (slower on 100,000 messages, see 30-TODO "blazingly fast").

## The move, without a big bang

1. Finish D100 (the card drawn from data) with card parts as typed contributions: the body from the source, the text
   read in a file from the OCR module, transcripts from Whisper, captures from their capturers.
2. **Pilot: the offline steps.** *Begun 2026-12-16:* `core/registry.py` (manifests, `register`, type matching, the
   steps of every module that can run), `kept/installed.py` (the build's list, the one place naming modules); OCR,
   Whisper and the embedding model register their manifests; the runner orders steps by type (a step waits for every
   step or producer whose results match what it accepts; the sync's downloads produce `file:`), the hand-written
   `after` names gone from them; the sync's offline steps are the registry's. Their settings are published by them: each module's
   `SECTION` and `DECLARES` (label, kind, help, when a change applies) in its manifest; the settings page and
   `kept settings` gather them from the registry, in the build's order. Their parsed form too: `OcrSettings`,
   `TranscriptSettings` and `SearchSettings` and their parsing live in their modules (`settings_type`, `parse` in the
   manifest); `core/settings.Settings` holds the core's sections as fields and the modules' in `sections`, each parsed
   by its module, read as before (`settings.ocr`), replaced with `with_section`. Their health checks (This PC, `kept health`) are
   theirs too (`health` in the manifest), listed in the build's order before the core's. Their engines in the extension points (D068: each
   engine's check, Test and resource limits) are theirs too (`engines` in the manifest); `steps/modules.py` keeps only
   X's and Telegram's until those became modules (step 4, done), and `all_engines()` gathers them for the page's Tests,
   `kept models test` and the runner's limits. Their tables are theirs (`tables` in the manifest:
   OCR's projections `ocr` and `description` of files, D249; Whisper's projections `speech`, D250; the embedding model's `vector_docs`, `vectors`),
   reached by others only through the services they publish (`services`: "documents" for the search index,
   "texts-of-message" for the word index); a test fails when any other file reads them (the schema in archive.py
   apart). Their tables' statements are theirs too (`schema` in the
   manifest): archive.derived_scripts() makes a new or lost derived.sqlite from the core's tables and each module's;
   older archives got these tables by their migrations, which stay as they were (a migration is history). *The pilot
   is done (2026-12-16).* OCR, the vision model, Whisper and the embedding model declare the four parts; the
   scheduler finds their work by type; their settings move into their modules and the settings page draws them from
   the registry. They are closest already (D068's modules, D090's readings by engine).
3. Search providers behind one `search` interface; `smart.find` the fusion. *Done 2026-12-16:* the embedding model
   publishes `search` (a query, the search's filters, a limit -> ranked messages); smart.find merges every provider
   with the words by reciprocal rank fusion, labels each hit by its provider ("meaning"), and says why one cannot
   run (`registry.Unavailable`). The words stay the core's until the word index is a module (it is written by
   versions today; D060's step 2).
4. Telegram and X as source modules (D060's adapters); the viewer stops knowing Telegram's specifics. *Begun
   2026-12-16:* X registers its manifest (`sources/x/module.py`): its engines (FxEmbed's and X's captions), what it
   captures of a link (`capture-link`: the thread, the captions; links.capture asks every module publishing it after
   Telegram's previews) and the card parts of its captures (`card-parts`: capture kind -> part, given a
   `message_data.CardContext`); the viewer no longer names them. Telegram registers its engine (its own voice
   transcripts, `sources/telegram/module.py`); `steps/modules.py` keeps the machinery only. The translation tabs
   are X's (`sources/x/translations.py`, asking Telegram's previews of FxEmbed's addresses). Addresses whatever their
   source (share trackers, mirror rules, previewers) are the core's (`core/urls.py`). A test lists the files outside
   Telegram's package that still import it (`REACHING_INTO_TELEGRAM` in test_registry): a new one fails, and a file
   that stops is taken off, so the list only shrinks. What only the source can read in its messages (their files,
   links, forward origin, a file role's name, a person's name) the core asks through `store/items.py`, which calls
   the services Telegram publishes (`registry.service`: the one provider while Telegram is the only source; D060's
   second source makes it a choice by the item's source); the viewer, duplicates and the assistants no longer import
   Telegram's helpers. The background run asks Telegram's `sync-and-capture` (`sources/telegram/background.py`: one
   session opened without asking, the chats synced, the links captured) and runs the registry's offline steps; the
   Doctor asks `links-never-asked` (which messages' links Telegram would still ask about: its capture's rules, in
   links.py). Checking stored files against what was declared is the core's (`store/verify.py`: it reads only the
   core's tables). The core no longer imports Telegram's code: the throttle paces any source's client and honours a
   `SourceError`'s flood wait (TDLib's `TdError` is one); applying the proxy to TDLib is the session's
   (`session.apply_proxy`), the proxy's settings and the web's proxy stay the core's; each module adds the versions
   of its own data formats (`formats`: Telegram's TDLib database). X asks Telegram's previews through `link-preview`
   (the client passed through untouched); the capture log (`link_captures`: settled, record) is the store's
   (`store/captures.py`), written by every capturer. *The services are done (2026-12-16):* outside Telegram's
   package only commands and pages still import it (`__main__.py`, `cli/*`, the login pages, the mirror check):
   step 5. The card still reads TDLib's message shape (render.py, message_data.py): D100 draws it from data.
5. Commands and pages published by modules: `cli/tree.py` and the viewer's routes built from the registry. *Done
   2026-12-16:* a manifest's `commands` (group -> summary and actions, `cli.tree.Action`) join the core's groups in
   `kept help`, the modules' first in the build's order (`registry.commands()`, `tree.groups()`); its `routes`
   (`"GET /api/telegram"`, `"POST /api/telegram/start"` -> a function given the archive and the query or the posted
   JSON) are answered by the viewer after its own (`registry.route`), a refusal (`registry.Refused`) a 400 with its
   reason, a POST behind the write token as every other, never logged with what was posted. Telegram's commands are
   its own (`sources/telegram/commands.py`, was `cli/telegram.py`), and so are its part of the Secrets page and of the
   setup guide, the web login's steps and a mirror's Test (`sources/telegram/pages.py`; the guide asks
   `sign-in-state`, `kept links test` asks `mirror-check`). The command line names no source: a source not logged in
   raises `registry.LoginRequired` (exit 4), and each module sets up its own logging (`logging`: TDLib's payloads).
   Which chats are archived is the store's (`chat_settings.loaded_chats`). Outside Telegram's package, only the
   build's list (`installed.py`) names it now. Still Telegram's in the frontend: its login component
   (`telegram.js`) inside the Secrets page and the guide's Telegram step; the top bar links no module's page yet
   (none has one).
   A module's items in the tray icon's menu are its own too (D210): its manifest's `tray` (`registry.TrayItem`),
   drawn by the tray above Stop serve without knowing them (Start with Windows, `extensions/startup`). So are its
   switches per chat (D211): its manifest's `chat_settings`, shown in the chat's ⚙ and the All chats table; and its
   circles on a run's strip (D212): its manifest's `stages`, each with its look, place and reason to be off. Its
   section and page are linked wherever a text names them (D213), with no change to places.js. Its parts of a
   message card are drawn by its own `card_parts` file (D214), and its part of the guide's levels and checks is
   its manifest's `levels` and `guide_checks` (D215). Its kind of text is named in the search help by its
   `text_words` (D216). A source declares how its chats behave (D217): its band of ids, synced or imported, its "now"
   words and its mark (`chats`, a `registry.ChatSource`).
6. **The platform apart: plugpoints (D218).** The registry's engine is a package of its own, its own repo
   (theaspect/plugpoints, laid out for PyPI), held in kept at `lib/plugpoints/` as a git subtree: changed and committed
   here, sent with `git subtree push --prefix=lib/plugpoints plugpoints master`. It imports the standard library alone.
   A consumer declares a `Point` (an id such as `kept.tray`, the type of its contributions, one or many, their
   order); a `Plugin` contributes to points by id in `contributes`, publishes `services` and has its own files in
   `resources`; a `Registry` holds one build's plug-ins in the order its composition (`kept.installed`) gives.
   *Step 1 done 2026-12-26:* kept's `registry` runs on it (`registry.REGISTRY`), a `Manifest` is a Plugin with
   kept's fields (`static` became `resources`), and app\kept.zip carries plugpoints beside kept. *Step 2, done 2026-12-26 (Manifest gone: a module is a
   `registry.Plugin`):*
   Manifest's own fields moved to points declared by their consumers (`registry.declare(Point(...))`), contributed by
   id in `contributes`; test_registry checks no contribution goes to an undeclared id. Done: `kept.tray` (tray.py),
   `kept.stages` (progress.py), `kept.card-parts` (viewer.py); `kept.levels`, `kept.guide-checks`, `kept.offer`
   (guide.py); `kept.chats` (store/items.py), `kept.chat-settings` (store/chat_settings.py), `kept.text-words`
   (viewer.py); `kept.pages`, `kept.routes` (viewer.py), `kept.commands` (cli/tree.py); `kept.settings` (core/settings.py, one
   `SettingsSection` a module), `kept.health` (core/catalog.py); `kept.dataflow`, `kept.steps` (core/dataflow.py, with the runner's
   helpers), `kept.engines`, `kept.limits`, `kept.models`, `kept.jobs`, `kept.components` (core/components.py, D239: what a kind of work needs to run, read by
   the circles and the Doctor, in place of the former `kept.doctor`), `kept.tables`, `kept.caches`.

Each step keeps the tests green and the archive working; each module gets its own tests against fakes of the services
it consumes.
