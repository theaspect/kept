+++
versions = ["7:7.1.6-0+deb13u1"]
scope = "build"
status = "approved"
date = 2026-12-26
[early]
"7:7.1.6-0+deb13u1" = "no registry gives its date; looked up: upstream 7.1.6 released 2026-12-01, Debian's security build after it, well past 14 days (Q229)"
+++
Decoding for the Linux image (Q69), in place of Media Foundation: a video's sound as 16 kHz WAV for Whisper, frames
for OCR; called as a command. Research only so far.

- Accepted with limits: `-nostdin -protocol_whitelist file -format_whitelist mov,mp4,matroska,webm,ogg,mp3,wav,flac,
  aac,gif,image2 -codec_whitelist h264,hevc,vp8,vp9,av1,mpeg4,aac,opus,vorbis,mp3,flac,pcm_s16le,mjpeg,png,gif`, only
  the `aresample`, `scale` and `fps` filters, a timeout and memory cap per call, a non-root user, no network,
  `--cap-drop=ALL`; the image rebuilt on every Debian security advisory.
- Rejected: BtbN static builds (one maintainer, no signatures, always under two weeks old, bundled libraries OSV cannot
  see); johnvansickle (stale, MD5 only).
- **Approved 2026-12-15 (Q71).**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
