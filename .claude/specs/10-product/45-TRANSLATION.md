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

## One circle (Q280: "a")

"🌐 Translate" on the run's strip, after Tube: texts left for the quick pass, then for Grok's; crossed out with why
when it cannot run (off, the model not downloaded). Its rank stays last (D176): it waits for the messages, the files
and text in pictures, and gives the graphics card up to them.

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

**Settings > Translation** (the module's section): on or off (on); the quick model (4B, 0.8B, none: only Grok);
the languages (*Translation tabs*, moved here from Links: the same setting, read by both).

## What it sends outside this PC

Only Grok's pass: an X post's id and the language, to FxEmbed, as today. The quick pass sends nothing.

## Plan

Each phase ends tested (the whole suite), linted, committed, installed, and checked on the installed kept; an upgrade
of the archive is tried on a copy first.

1. **Projections' store** (D236): tables `texts` (a text resource: its hash, its words, its language when known) and
   `projections` (resource kind and key, kind, language, producer, strength, version, status, detail, value, made
   at), schema 47; the point `kept.producers` (a producer: kind, name, strength, the resources it takes, version); the
   generic "what is left for this producer" (no projection at least as strong; errors a day old) and "keep this
   answer". Tests with made-up producers. Nothing visible yet.
2. **llama-server shared:** the process (start, health, stop, a key and a port of its own) taken out of the vision
   engine, with an optional projector and its context size; a text chat beside the picture one. Text in pictures
   unchanged (its tests, and pictures read on the installed kept). One process per model for every step using it.
3. **The Translation module** (`extensions/translate`): its settings, its circle, its step (the quick pass: suppliers'
   texts, the producer chosen, chunks for a long article), its producers `qwen-4b` and `qwen-0.8b`, the word index's
   `translation` column, the card's tabs for every source, `is:translated`, the Doctor's line. Suppliers: Telegram
   (messages, previews, articles) and X (posts, likes). Measured on made-up texts: seconds per post for each model,
   written here.
4. **Grok as a producer:** the X module publishes `grok` (strength 3, X posts) in place of its own step
   (`x-translations`, D141); its 5,162 translations and 20,810 "none" answers become projections (an archive upgrade
   tried on a copy), never asked again; its tabs drawn by the common code.
5. **After it, one at a time** (Q283: "a"): text in pictures and descriptions, speech, vectors onto projections; link
   captures last.

## Open

- Instant View articles are long (thousands of words): their cost is measured in phase 3 before they are queued; the
  estimate goes here with the measured pace.
