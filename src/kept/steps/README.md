# Offline steps: text in pictures, transcripts, search by meaning

The offline steps make the archive searchable beyond the words people typed. They read the text in pictures, hear
what is said in videos and voice messages, and build a search index by meaning. They run on your PC, with the models
kept downloads when you ask, and they never need Telegram.

[Back to the main README](../../../README.md)

## When they run

- After each Telegram sync and each X import, on what it brought in.
- In the background, while kept runs and nothing else does (Settings > *In the background* > *Offline steps*).
- When you start them: the *Offline steps*, *Read text in pictures* and *Transcribe* jobs on the 🏃 Jobs page, or
  `kept steps run`, `kept ocr read` and `kept whisper transcribe` (each takes `--chat ID`, repeatable).

Each file is read once, by its content: a picture saved in ten messages is read once. A result is kept with the
engine and model that made it, so switching to a better engine reads the files again and keeps both results. Each
chat can switch text in pictures and transcripts off in its own settings.

The steps share the graphics card: models run side by side when they fit in its memory together, and otherwise take
turns. Shorter work goes first, so transcripts and the search index are not stuck behind hours of picture reading.
`kept jobs list` shows which step holds or waits for the card.

## Text in pictures

Every stored picture, and frames of videos, is read for its text. The text shows under the picture (📝, folded) and
search finds it.

**Engines**, tried in the order you set. The first one switched on that can run here reads the pictures:

| Engine | What it does |
| --- | --- |
| Qwen3.5-4B (vision model) | reads the text and writes a one-sentence description of the picture, which search by meaning finds. Better: about 5 seconds a picture on a 4 GB graphics card. The default |
| Qwen3.5-0.8B (vision model) | the same, faster (about 1 second), less careful |
| Windows OCR | Windows' own, offline and instant; weaker on screenshots and memes; reads only the languages installed. Reads the pictures while no vision model is downloaded |

**Test** beside an engine reads three of your pictures with it, right on the settings page (`kept models test NAME`
does the same).

**Windows OCR languages.** Windows needs its OCR component for each language. The settings page's *This PC* panel
shows the commands that install a missing one, with a Copy button. Run them in a terminal opened as administrator, for
example:

```
dism /Online /Add-Capability /CapabilityName:Language.OCR~~~en-US~0.0.1.0
```

**Videos:** the first frame is read by default. You can also read one frame every N seconds, up to a number of
frames. Only texts that differ are kept.

Settings (📝 *Text in pictures*):

| Setting | Default |
| --- | --- |
| Engines, in order | Qwen3.5-4B, then Windows OCR (Qwen3.5-0.8B available) |
| Languages | ru, en-US: each reads the picture, and the reading with the most letters in plausible words wins |
| Vision models: the question for the text / for the description | the questions a vision model is asked, shown in full and editable, with Reset. A new wording reads the pictures again |
| Video frames read | 1 (0: videos are not read) |
| A frame every | 0 seconds: only the first frame |
| Windows OCR: pictures at once | 2 (advanced) |

## Transcripts

What is said in videos and voice messages becomes text: shown under the message (💬, 🗣), and searchable.

**Video transcripts**, sources tried in order:

| Source | What it does |
| --- | --- |
| FxEmbed captions | the captions X shows on a linked x.com post's video, as FxEmbed lists them ([X module](../sources/x/README.md)) |
| X captions | the same captions, asked from X's video server |
| Whisper | speech to text on your PC, for every other stored video (GIFs have no sound) |

**Voice messages**, in order:

| Source | What it does |
| --- | --- |
| Telegram | Telegram's own transcript (Telegram Premium, or its few free tries a week), asked during a sync |
| Whisper | speech to text on your PC, for the ones Telegram refused |

**Whisper** is whisper.cpp's command-line tool with the Whisper large-v3-turbo model (574 MB). It runs on the
graphics card through Vulkan (about ten times faster) or on the processor; a missing GPU build falls back to the
processor. It hears files in batches, so the model loads once per batch, and at below-normal priority by default, so
the PC stays usable. Videos longer than 30 minutes are skipped by default.

Settings (🗣 *Transcripts*): Video transcripts, in order; Voice messages, in order; Whisper runs on (GPU or CPU); GPU
(which graphics card: automatic picks the first dedicated one); Files per run (16); Runs at once (1); CPU threads (0:
the cores minus two); Priority (below normal, only when idle, normal); Longest video heard (30 minutes); and, advanced,
the model file and the whisper-cli path.

## Search by meaning

Every text in the archive gets a vector: each message's text with its link preview, the text read in each picture and
video, each picture's description, and each transcript. Long texts are cut into overlapping passages. A search with
words then also asks the index for matches by meaning, and merges the two lists. Each hit says whether it matched by
its words, by its meaning, or both. Filters (`in:`, `after:`, `#tag`…) apply to both. Without the index or the model,
the search says so and uses the words alone.

Settings (🔎 *Search by meaning*):

| Setting | Default |
| --- | --- |
| Search by meaning | on: build the index after each sync, and merge its matches into searches |
| Model | Qwen3-Embedding 4B (better, 2.5 GB), or Qwen3-Embedding 0.6B (faster, 639 MB). A different model builds the whole index again |
| Index on | the graphics card, or the processor. Searches themselves use the processor for their one short text |

The index lives in `rebuildable\derived.sqlite` and can always be made again.

## Models

kept carries no models: it downloads them into the data folder's `downloadable\models\` when you ask. Each download
resumes after an interruption, goes through the proxy for other sites, and is checked against a pinned SHA-256
before use. A file that does not match is deleted.

| Model | Size | For |
| --- | --- | --- |
| Whisper large-v3-turbo (q5_0) | 574 MB | transcripts |
| Qwen3-Embedding 4B (Q4_K_M) | 2.5 GB | search by meaning (better) |
| Qwen3-Embedding 0.6B (Q8_0) | 639 MB | search by meaning (smaller, faster) |
| Qwen3.5 4B (Q4_K_M) and its projector | 3.4 GB | text and descriptions of pictures (better) |
| Qwen3.5 0.8B (Q8_0) and its projector | 1.0 GB | text and descriptions of pictures (faster) |
| Faces: YuNet, SFace and ONNX Runtime | 59 MB | finding people in pictures ([People](../extensions/people/README.md)) |

The setup guide's *Photos, videos and search* step chooses a level for you:

- **Light:** nothing to download. Windows OCR, the captions X and Telegram already have, no search by meaning.
- **Recommended:** Whisper, Qwen3-Embedding 0.6B and Qwen3.5 4B.
- **Best:** Whisper, Qwen3-Embedding 4B and Qwen3.5 4B.

Settings > *Data and models* shows each model, whether it is here, and what needs it, with a Download button (the
download runs as a job). `kept setup level light|recommended|best` sets the same level.

## Commands

| Command | What it does |
| --- | --- |
| `kept steps run [--chat ID ...]` | every offline step at once, each within its limits |
| `kept ocr read [--chat ID ...]` | only text in pictures |
| `kept whisper transcribe [--chat ID ...]` | only Whisper, for videos and voice messages |
| `kept models list` | each model: here or missing, and what needs it |
| `kept models download NAME` | download one (resumes; checked by SHA-256) |
| `kept models check` | hash every present model file again |
| `kept models test NAME` | an engine's Test, as on the settings page |
| `kept health` | this PC's checks: the graphics card, Whisper, Windows OCR, the models, search by meaning, Telegram's connection |

## What it sends outside this PC

Nothing while the steps run: Whisper, the vision models, Windows OCR and the embedding model all work on your PC.

- **Hugging Face** (`huggingface.co`), only when you download a model; GitHub for the Faces model.
- The captions of X videos come from FxEmbed and X's video server, as the [X module](../sources/x/README.md) explains,
  and Telegram's voice transcripts from Telegram.
