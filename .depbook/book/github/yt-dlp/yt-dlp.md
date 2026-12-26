+++
repository = "https://github.com/yt-dlp/yt-dlp"
registry = "https://pypi.org/project/yt-dlp/"
feeds = []
publisher = "the yt-dlp organization (Grub4K, bashonly, seproDev, pukkandan and others)"
license = "Unlicense; the PyInstaller exe GPL-3.0-or-later"
reviewed = "2026.12.06"
checked = 2026-12-23
+++
Downloads videos from YouTube and many other sites; a fork of youtube-dl. Since 2020-10-26; 217.6k stars, 19.3k forks,
many maintainers; a release every few days (2026-12-23).

- 2026.12.06 released 2026-12-06: `yt-dlp.exe`, 23,634,477 bytes, SHA-256
  `ac8abef21e2c2a6a341cff7969b05497aad40390b22beb5ab1bd1cdcf8792df5` (GitHub's digest). The release signs
  `SHA2-256SUMS` (`SHA2-256SUMS.sig`).
- The exe holds Python and the `default` extras pinned at the tag: yt-dlp-ejs ==0.9.0, brotli, certifi
  >=2026.10.19, mutagen, pycryptodomex, requests >=2.32.2,<3, urllib3 >=2.0.2,<3, websockets >=13.0, curl_cffi. Read
  from the exe: curl_cffi 0.17.0 and websockets 17.4, OSV none.
- **yt-dlp-ejs 0.9.0** (https://github.com/yt-dlp/ejs, the same team, uploaded 2026-12-05; Unlicense AND MIT AND ISC):
  solves YouTube's JavaScript challenge; needs a JavaScript runtime.
- OSV (2026-12-23): none for 2026.12.6 nor yt-dlp-ejs 0.9.0. 22 older entries, fixed by 2026.7.4: `--exec` and
  `--netrc-cmd` command injection, aria2c manifests, cookie leaks through external downloaders, file names.
- Chrome and Edge cookies cannot be read on Windows since app-bound encryption (Chrome 127+; issues #10927, #15636).
