# Tube videos

An extension that downloads the videos your chats link to on YouTube, Rutube and the other sites you list, when
Telegram gave no file for them. Each video is kept with every message linking it: the card plays it under the link,
and the picture reader, Whisper and the search take it like any other video.

[Back to the main README](../../../../README.md)

## Turning it on

It is off until you turn it on: it fetches from the sites, possibly signed in as you.

1. **Settings > Data and models:** download **Tube videos** (230 MB: yt-dlp, Deno and FFmpeg, each checked against
   its pinned SHA-256; see depbook, .depbook/).
2. **Settings > Tube videos:** switch on *Download linked videos*.

The background run then fetches one video at a time, 30 seconds apart, whichever the site. Its circle on the run's
strip is **▶ Tube**.

## Which sites

**Settings > Tube videos > Sites:** `youtube.com, rutube.ru` at first. Add any site yt-dlp can download from, by its
address (`vimeo.com`); a link counts on the site or below it (`www.`, `m.`). `youtube.com` stands for all of
YouTube's addresses (`youtu.be` too). Emptied, the list goes back to the first one.

Each video is fetched once, however many messages link it: a YouTube video by its id, another site's by its link
without share trackers (`utm_source=…`) and without `#…`. A site's bare address (`https://rutube.ru/`) is not a
video, and a link to a channel or a playlist is left out (yt-dlp stops at its first video).

## Which chats

Each chat has its own *Tube videos* setting (the chat's ⚙ settings): **With ★** (the default: while the chat is ★ on
the main page), **On** or **Off**.

## Settings

- **Through a proxy of its own:** for when this PC reaches the sites only through a proxy (their names do not even
  resolve here) while the rest of kept goes direct. Empty: as Settings, Proxy says. Else its address, e.g.
  `http://127.0.0.1:8118` or `socks5://127.0.0.1:1080`.
- **Best quality:** the height to download at or below (720 by default: about 0.5 to 1 GB an hour of video).
- **Signed in with**, for every listed site:
  - **None** (the default): as anyone, for public videos.
  - **Firefox's:** your sessions in Firefox. Chrome and Edge cannot be read on Windows (their cookies are locked to
    the browser since Chrome 127).
  - **A cookies.txt file:** exported from your browser, best from a private window that you then close. kept gives
    yt-dlp a copy; your file is never changed.

  Videos shown only to signed-in viewers (age-restricted, members only) need one. Many downloads under your account
  may get it asked to prove it is not a bot; kept then stops for the run and tries again later.

## What happens to each video

| The site says | kept |
|---|---|
| the video | downloads it once, at the quality cap, as one MP4 (FFmpeg joins its video and audio) |
| private, removed, members only, the channel gone, not found (404) | says so on the card, never asks again |
| the link is a channel or a playlist | says so on the card, never asks again |
| anything else (a network error, a busy server) | asks again a day later |
| sign in to prove this is not a bot, or too many requests | stops for this run |

A video Telegram already gave (its link preview's own video) is never fetched again.

## How it works

- `tube.py`: the step (`VideoStep`): which videos are left (`wanted`, by the listed sites), yt-dlp's words
  (`command`), one video fetched (`fetch`), the answer kept (`keep`), the card part (`card_part`).
- `module.py`: its settings (still the `[youtube]` section of settings.toml, the name it had before it took other
  sites), its downloads (`TOOLS`), its pace (`net:tube`: one at a time, 30 s between two starts), its health line and
  the Doctor's line.
- What it keeps: a YouTube video as file `youtube:<id>` (role `youtube.video`) with link captures of kind `youtube`;
  another site's as file `tube:<hash of its link>` (role `tube.video`) with captures of kind `tube`.
- The card draws its parts from `web/card-parts.js` (`capture:tube`, `capture:tube-gone`).
