# Translation

An extension that translates the texts of your messages that are not in your languages, on this PC: a tab beside each
text ("🇷🇺 Russian · this PC"), and the search finds a message by its translation. A text met in several chats is
translated once. Nothing leaves this PC.

[Back to the main README](../../../../README.md)

## What it translates

Each message's text, from Telegram and from your X posts and likes, into each language of **Settings > Links >
Translation tabs** (Russian at first), when it has three words or more beside its links, hashtags and names, and is
not in that language already (for Russian: it does not read as Russian). And each link preview's title and
description, of the preview a text message's card shows first: its translation is a tab beside the preview (a
link FxEmbed translated already is left alone). Instant View articles come next.

## Who translates

- **Qwen3.5-4B** on this PC (the default), or **Qwen3.5-0.8B** (faster, weaker): **Settings > Translation > Model**.
  It is the model that reads your pictures, in the same llama-server process, so it takes the graphics card's memory
  once.
- **X's own translation (Grok)**, through FxEmbed, for X posts: its circle is "Grok".

A text with a translation at least as good is left alone: Qwen-0.8B skips what Qwen-4B translated, and both skip a post
Grok translated. A better translation coming later is kept beside the first: both tabs show.

## When

In the background run after messages and files (D176), taking turns on the graphics card with text in pictures
(D241): each keeps it for its turn ([background] card_turn_minutes) while the other waits. Its circle, **🌐 Translate**,
says why while it waits. About 3 to 5 seconds a text on an RTX 3050 Ti with the 4B model.

## Settings

- **Translate on this PC:** on by default.
- **Model:** Qwen3.5-4B (better), Qwen3.5-0.8B (faster), or none (only X's Grok).

The model is downloaded in **Settings > Data and models** (the vision model of the same size).

## How it works

- `translate.py`: which texts (`messages`, the supply, and every other module's `translatable`: Telegram's link
  previews; `worth`), what is left (`wanted`, by the projections' rule),
  the engine (the shared llama-server, a request per chunk of about 1,500 characters), the step (`TranslateStep`), the
  tabs (`translations_by_message`, a page of cards at once: beside the text, and beside the preview through its
  source's `previews-of-messages`) and the word index's column `translation` (`texts_of_message`).
- `module.py`: its settings, its conditions and component (why its circle is crossed out, the Doctor's line), its
  producers `qwen-4b` (strength 2) and `qwen-0.8b` (strength 1), its circle.
- Each translation is a projection of the text (`store/projections.py`, D236): `(text, translation, ru)` by the model,
  its version, ok or an error asked again a day later.
