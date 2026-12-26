+++
repository = "https://git.ffmpeg.org/ffmpeg.git"
registry = "https://tracker.debian.org/pkg/ffmpeg"
feeds = []
publisher = "the FFmpeg project; Debian's build"
license = "LGPL-2.1-or-later; Debian's build GPL-2.0-or-later"
reviewed = "7:7.1.6-0+deb13u1"
checked = 2026-12-15
+++
Video and audio. Since 2000; 69.5k stars (GitHub mirror); dozens of active developers (michaelni 31,225 commits).
Debian's build links x264, x265 and xvid, so it is GPL-2+.

- Debian trixie-security `7:7.1.6-0+deb13u1` (upstream 7.1.6, 2026-12-01).
- OSV (Debian:13, 7.1.6): 52 open hits, unrated. About 30 in filters; others in network protocols, IMF, DASH, hardware
  back-ends, muxers and encoders; in decoders: CVE-2025-52290 (h264 NULL dereference, a crash), CVE-2026-125224
  (Vorbis CPU exhaustion), CVE-2026-125243 (JPEG-LS uninitialised memory in the output frame), CVE-2026-150003
  (swscale, 8.0+ only).
- Pulls in: libavcodec61 (about 35 codec libraries), libavfilter10, libavdevice61 (SDL2, PulseAudio, ALSA, X11, Mesa).
