# Translation: every text not in the user's language, on this PC first, then better where there is better

**Status: spec (D237, Q276-Q284, 2026-12-29).** The first user of resources and projections (D236,
20-technical/30-DATA-MODEL).

## What it is for

The user, on an English liked post with no translation: "why not translated?". FxEmbed (D141) gave a translation for
5,162 X posts (all by X's Grok) and none for about 13,700 more that are not in Russian (12,900 in English); 5,908 it
no longer has; 16,981 waited. Telegram's own messages, link previews and Instant View articles were never translated.
The user: "can we translate using model?" (Q276: "a", "yes we could do a fast quick translation and then gradually run
a grok own translation", "let's extract translation as a service with the own bubble", "like we do with supplier
consumer services").

## What is translated (Q277: "c")

Into each language of *Translation tabs* (today Russian), each text that is not in it already:

| Supplier | Its texts | Today, not in Russian |
| --- | --- | --- |
| X | your posts and liked posts | 57,586 (8.4 million characters) |
| Telegram | a message's own text or caption | 5,750 (1.2 million characters) |
| Telegram | a captured link preview's title and description | of 16,585 previews |
| Telegram | an Instant View article's text | of 5,433 articles, each long |

A supplier publishes the service `translatable`: the texts of its resources, with their language when it knows it (X
says; else "does not read as Russian" for Russian, as today: `reads_as_russian`). The same text met twice is one
resource, translated once. Not translated: text under 3 words, links and hashtags alone, text already in the target
language.

## Who translates, and in which order (Q278, Q279, the user's strength rule)

| Producer | Strength | Takes | Pace |
| --- | --- | --- | --- |
| `qwen-0.8b`: Qwen3.5-0.8B on this PC | 1 | any text | the fastest, the weakest Russian |
| `qwen-4b`: Qwen3.5-4B on this PC | 2 | any text | the default (Q279: "allow both, default is 4b") |
| `grok`: X's own, through FxEmbed | 3 | X posts | 1 a second, FxEmbed's pace |

- **The quick pass** first: the model chosen in Settings (4B, or 0.8B), for every text without a translation at
  least as strong. A post Grok has translated already is never translated here.
- **The better pass** after it, gradually: Grok, for each X post without Grok's translation, also those the quick
  pass did. Grok's "no translation" is kept (`unavailable`, never asked again) and leaves the quick one standing.
- **Both are kept and shown** (Q278: "b"): the card's tabs "Original", "Russian · this PC", "Russian · Grok"; only
  those that exist. A tab's tip says from which language, by whom, when.
- 0.8B is skipped where 4B has translated (the user: "если более мощная есть более простую можно пропустить").
- FxEmbed's translations of x.com links inside Telegram messages (D040, a preview tab with its pictures) stay as they
  are: a page's projection of their own, outside this module.

## Two circles, one per kind of work (Q285: "a", replacing Q280's one)

A circle is one kind of work the user knows, with one resource behind it; a waiting circle says why, in words, and
tells a resource from the user's order:
- **"🌐 Translate"**: the translation on this PC. It uses the graphics card: "waits for the graphics card: text in
  pictures goes first".
- **"Grok"**: X's own translations, through FxEmbed. It uses neither the card nor Telegram: "waits its turn:
  messages and files go first (your order, D176)", or FxEmbed's pace.

Both are crossed out with why when they cannot run (off, the model not downloaded). Grok's rank stays last (D176); the translation on this
PC takes turns on the card with text in pictures (Q289, D241).
Resources have their place on the Jobs page (Limits), never a circle of their own. The same rule holds for every
circle (the user: "сейчас пользователь будет введен в заблуждение почему перевод может блокировать и телеграм и
жпу").

## The graphics card

The 4B model reads pictures already (text in pictures, descriptions). Two copies do not fit a 4 GB card, so the
translation does not load its own: **one llama-server process per model, shared** by every step that uses that model
(pictures and texts), taken under the card's lease as today. The 0.8B one, when chosen, is a second, small process.

## Where it shows

- **The card:** translation tabs over the text, for every source (today only X items have them): the message's text,
  each link preview's description, an article's page (`/iv/N`) with a tab of its translation.
- **Search:** a column `translation` in the word index (`seen:translation`): a Russian search finds an English post.
  The X module's `captions` column no longer carries translations.
- **The tags:** `is:translated` (any translation), and the Doctor's line "Texts not translated yet".

## Settings

**Settings > Translation** (the module's section): on or off (on); the quick model (4B, 0.8B, none: only Grok). The
languages stay **Settings > Links > Translation tabs** for now, read by both (moving them is a settings change of its
own).

## What it sends outside this PC

Only Grok's pass: an X post's id and the language, to FxEmbed, as today. The quick pass sends nothing.

## Plan

Each phase ends tested (the whole suite), linted, committed, installed, and checked on the installed kept; an upgrade
of the archive is tried on a copy first.

0. **plugpoints after OSGi** (its D008 and D009, kept's Q286-Q287, D238; built 2026-12-29): ranked services with properties and LDAP filters,
   requirements and capabilities, versions; the bare service form deprecated. Then kept's dataflow (`accepts`,
   `produces`, `publishes`, `consumes`) as requirements and capabilities, its `text:` families as filters, "a service
   nobody publishes" caught by a test; kept's services moved to `Service` module by module, and the bare form removed
   from plugpoints once none is left.
1. **Projections' store** (D236; built 2026-12-29: `store/projections.py`, schema 47, producers published as ranked
   services `projection-producer`): tables `texts` (a text resource: its hash, its words, its language when known) and
   `projections` (resource kind and key, kind, language, producer, strength, version, status, detail, value, made
   at), schema 47; the point `kept.producers` (a producer: kind, name, strength, the resources it takes, version); the
   generic "what is left for this producer" (no projection at least as strong; errors a day old) and "keep this
   answer". Tests with made-up producers. Nothing visible yet.
1b. **Satisfied or not, and why** (D239; built 2026-12-29: `core/components.py`; Tube, OCR, Whisper, search by meaning
   and finding people moved onto it) (OSGi's Declarative Services and Conditions, Q288: "a"): a component (a step, a
   module's feature) requires conditions ("the 4B model is downloaded", "Telegram is logged in", "the card is free",
   "messages and files are done": the user's order); one state, satisfied or not with the reason, read by the circles,
   the Doctor, the health lines and the steps' factories in place of each module's own `stage_off` and Doctor line.
   After iPOPO (plugpoints' 30-OSGI): a condition is a `Condition` service with `osgi.condition.id`, required by a
   filter like any service; three states, satisfied, unsatisfied (why: each unmet requirement as plain data) and
   failed (its error, kept until retried); and the chase: who would provide an unmet requirement and in which state,
   so the Doctor tells "nobody provides it" from "its provider waits for something else".
2. **llama-server shared** (built 2026-12-29: `steps/llama.py`, a `Spec` per model, a pool with its users counted; the
   card's lease counts a model a process has loaded once, `Need.model`): the process (start, health, stop, a key and a port of its own) taken out of the vision
   engine, with an optional projector and its context size; a text chat beside the picture one. Text in pictures
   unchanged (its tests, and pictures read on the installed kept). One process per model for every step using it.
3. **The Translation module** (`extensions/translate`; built 2026-12-29 for the messages' texts, Telegram and X, as
   3a; link previews built 2026-12-30 as 3b: the preview a text message's card shows first, its title and description
   two texts, supplied by Telegram's `sources/telegram/translatable.py` (`translatable`, `previews-of-messages`), a tab
   "🇷🇺 Russian · this PC" beside the preview, in the word index too: 9,630 texts on the user's archive, 1.9 million
   characters, found in 4.5 s; Instant View articles built the same day as 3c, translated when asked (Q291, D242):
   the texts each article's page shows, a Translate button and a tab on /iv/N, or all of them after every message
   when Settings say so): its settings, its circle, its step (the quick pass: suppliers'
   texts, the producer chosen, chunks for a long article), its two circles (Q285), its producers `qwen-4b` and `qwen-0.8b`, the word index's
   `translation` column, the card's tabs for every source, `is:translated` (built 2026-12-30: D244), the Doctor's line. Suppliers: Telegram
   (messages, previews, articles) and X (posts, likes). Measured on made-up texts: seconds per post for each model,
   written here.
4. **Grok as a producer** (built 2026-12-30, D246): the X module publishes `grok` (strength 3, X posts), its step
   (`x-translations`, D141) keeping projections; its 5,162 translations and 20,810 "none" answers become projections
   (schema 48, tried on a copy), never asked again; its tabs drawn by the common code.
5. **After it, one at a time** (Q283: "a"): text in pictures and descriptions, speech, vectors onto projections; link
   captures last. Text in pictures (Q293: "a"): the engines' strength is Settings' engine order (4B, then Windows
   today), so Windows no longer reads a picture the 4B model has read, and the reading shown follows the order as
   D090's does. Built 2026-12-30 (D249, schema 49): readings and descriptions are projections of their files, in
   archive.sqlite. Speech built the same day (D250, schema 50): transcripts are projections of their files. The
   vectors stayed a rebuildable index in derived.sqlite (Q295, D251) until 5b.3 moved them to the costly level (D259). Link captures last, still to come.
5c. **Link captures onto projections** (Q297: "a and b let's do all for consistency"; D252), one kind a commit, each
   upgrade tried on a copy, after the foundation. Built 2026-12-30: 1 to 9, 11 and 12 (schemas 51 to 61); 10 on
   2027-01-01 (schema 63, Q299: "a"; Whisper still hears a file Telegram has no transcript for).
   1. The foundation: a page is a resource (`page`, its cleaned URL: core/urls.clean_url); a message's pages are its
      links; a card finds a page's files by their file id, whichever message downloaded them; a projection's earlier
      answers are kept apart (`projection_history`), so an article looked at again keeps every version (Q133).
   2. Telegram's link previews: the page's `preview` by `telegram`.
   3. Mirrors' previews: the page's `preview` by the mirror (fixupx, ...), beside Telegram's as tabs.
   4. Instant View: the page's `article` by `telegram`, its versions in the history.
   5. Threads and their posts: the page's `thread` (its posts inside it).
   6. Captions: the page's `captions`.
   7. Linked videos (YouTube, Tube): the page's `video`, its file found by the page.
   8. FxEmbed's translations of x.com links: the page's `translation`.
   9. X's items (`x_post`): the item's `x-post` (the record FxEmbed gave of a liked post).
   10. Telegram's voice transcripts: the voice file's `speech` by `telegram`, stronger than Whisper, which skips what
       Telegram transcribed by the projections' rule instead of its own.
   11. Linked Telegram messages and stories: the item's `linked-message`, `story`.
   12. Grok's old answers (`x_translation`), read by nothing since step 4: removed (the archive backed up first).
5b. **Backup levels** (Q296: "a", after step 5, before 6; the user's idea): by what losing it costs, a folder each:
   **crucial** (the archive: messages, versions, tags and notes; the secret store; settings; Telegram's login, ~2 GB),
   **irreplaceable media** (the stored files, ~7 GB and the files), **costly to redo** (projections: translations,
   text in pictures, speech; vectors, ~2.5 GB; face fingerprints: days of the graphics card), **rebuildable** (the word
   index, facts, picture fingerprints), **downloadable** (models, tools), **scratch** (temp, live state, logs, the
   viewer's cache); **sensitive** (the secret store, the login) a property across them: a copy of it stays
   encrypted. Settings > Data shows each level's size and what losing it costs; `kept backup` copies the levels chosen,
   consistently while kept runs; the copy before an upgrade holds the crucial level only. Projections leave the archive
   for their own file in the costly level (Q284's "in the archive, backed up" becomes "in the costly level, backed up
   when chosen"), and the vectors join them there (D251 revisited).
   Its steps (Q300, Q301, Q302: "a" each), one commit each: 1. the levels' folders, moved once (D254, built
   2027-01-01); 2. projections into `costly/projections.sqlite`, attached (archive 62, built 2027-01-01: the archive
   2.24 -> 1.54 GB, the projections 0.48 GB); 3. vectors and faces into `costly/` (archive 66, built 2027-01-01,
   D259: `costly/vectors.sqlite` 2.15 GB with its trained buckets, `costly/people.sqlite` 0.04 GB; derived.sqlite
   2.84 -> 0.45 GB, 75 s on a copy of the user's archive, every search answering as before);
   4. `kept backup`: one mirror folder chosen in Settings, updated in place (the databases copied consistently,
   a stored file only when new), on demand (the command, a button) and on an optional schedule, off by default.
   Built 2027-01-01 (D260): the module `extensions/backup`, `kept backup run` and `status`, the job Back up (its
   schedule the Jobs page's, as any job's).
6. **kept's own caches by the registry's `generation`** (the user, 2026-12-30: "можно использовать для отзывчивости"):
   what kept derives from the modules on every request (the stages, the word index's columns, the dataflow, the
   components' states) measured, and the costly ones kept until the registry changes, as `chat_sources` is.
   Measured 2027-01-01, warm, from the source tree: the word index's columns, the text kinds, the derived and own
   files' scripts 0.1 to 0.2 ms each (plugpoints keeps its contributions until the registry changes already);
   `dataflow.steps` 3.7 ms; a component's state 0.2 to 2.9 ms; the Doctor's component lines 6.5 ms. None is worth a
   cache of its own (85-BUG-PATTERNS 15: a cache keyed on less than what made it): nothing kept. The slow requests
   were the data's, not the modules': `/api/data` 3.3 to 4.8 s (media/'s walk: now its record, 87-SLOW-PLACES), a
   big chat's list 0.8 s (to investigate there).

## Open

- Instant View articles, measured 2026-12-30 (Q291): of 5,020 articles, 139,199 texts on their pages, 107,744
  distinct, 51,688 worth translating into Russian in 3,993 articles: 10.2 million characters (an article's median
  671, the longest 158,478; a text's median 122). At 3 to 5 s an average message (163 characters) with the 4B model,
  about 50 to 85 hours of the card: translated when asked until a bigger model (D242). Measured on the card
  (2026-12-30, the user's first article asked for, RTX 3050 Ti, the 4B model): 7 texts, 1,902 characters in 37 s after
  11 s loading it, about 51 characters a second, 5 s a text: all the articles, about 56 hours. It waited 26 minutes
  for the card first: Whisper's turn, then the search index's vectors, ahead in the queue.
