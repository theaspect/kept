+++
repository = "https://github.com/GyanD/codexffmpeg"
registry = ""
feeds = ["https://github.com/FFmpeg/FFmpeg"]
publisher = "Gyan Doshi (gyan.dev)"
license = "GPL-3.0-or-later as built"
reviewed = "9.0.2"
checked = 2026-12-23
+++
The Windows build of FFmpeg that ffmpeg.org's download page links to, built from FFmpeg's own sources. The builds'
repository since 2020-10-24, 2,700 stars, one maintainer.

- 9.0.2 released 2026-09-20: `ffmpeg-9.0.2-essentials_build.zip`, 114,768,076 bytes, SHA-256
  `60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba` (GitHub's digest; 575,809 downloads). Inside
  `bin/ffmpeg.exe`, 105,423,872 bytes, SHA-256 `3256173f3f8bffd7df12227c68adf68025edb1832273a9530688a7bb1ed8edec`.
- Built `--enable-gpl --enable-version3`; libraries linked statically.
- OSV (2026-12-23): none for 9.0.2 (OSS-Fuzz `ffmpeg`); OSV tracks FFmpeg by commit, so weak evidence. FFmpeg's
  decoders get CVEs regularly.
