# YouTube videos

An extension that downloads the YouTube videos your chats link to, when Telegram gave no file for them. Each video is
kept with every message linking it: the card plays it under the link, and the picture reader, Whisper and the search
take it like any other video.

[Back to the main README](../../../../README.md)

## Turning it on

It is off until you turn it on: it fetches from YouTube, possibly signed in as you.

1. **Settings > Data and models:** download **YouTube** (230 MB: yt-dlp, Deno and FFmpeg, each checked against its
   pinned SHA-256; see depbook, .depbook/).
2. **Settings > YouTube videos:** switch on *Download linked YouTube videos*.

The background run then fetches one video at a time, 30 seconds apart.

## Which chats

Each chat has its own *YouTube videos* setting (the chat's ⚙ settings): **With ★** (the default: while the chat is ★
on the main page), **On** or **Off**.

## Settings

- **Through a proxy of its own:** for when this PC reaches YouTube only through a proxy (its name does not even
  resolve here) while the rest of kept goes direct. Empty: as Settings, Proxy says. Else its address, e.g.
  `http://127.0.0.1:8118` or `socks5://127.0.0.1:1080`.
- **Best quality:** the height to download at or below (720 by default: about 0.5 to 1 GB an hour of video).
- **Signed in with:**
  - **None** (the default): as anyone, for public videos.
  - **Firefox's:** your YouTube session in Firefox. Chrome and Edge cannot be read on Windows (their cookies are
    locked to the browser since Chrome 127).
  - **A cookies.txt file:** exported from your browser, best from a private window that you then close. kept gives
    yt-dlp a copy; your file is never changed.

  Videos shown only to signed-in viewers (age-restricted, members only) need one. Many downloads under your account
  may get it asked to prove it is not a bot; kept then stops for the run and tries again later.

## What happens to each video

| YouTube says | kept |
|---|---|
| the video | downloads it once, at the quality cap, as one MP4 (FFmpeg joins its video and audio) |
| private, removed, members only, the channel gone | says so on the card, never asks again |
| anything else (a network error, a busy server) | asks again a day later |
| sign in to prove this is not a bot, or too many requests | stops for this run |

A video Telegram already gave (its link preview's own video) is never fetched again.

## How it works

- `youtube.py`: the step (`VideoStep`): which videos are left (`wanted`), yt-dlp's words (`command`), one video
  fetched (`fetch`), the answer kept (`keep`), the card part (`card_part`).
- `module.py`: its settings, its downloads (`TOOLS`), its pace (`net:youtube.com`: one at a time, 30 s between two
  starts), its health line and the Doctor's line.
- The card draws its parts in `viewer/web/components/message-body.js` (`capture:youtube`, `capture:youtube-gone`).
