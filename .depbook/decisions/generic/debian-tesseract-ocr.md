+++
versions = ["5.5.0-1+b1"]
scope = "build"
status = "approved"
date = 2026-12-26
[early]
"5.5.0-1+b1" = "no registry gives its date; looked up: upstream 5.5.0 released 2024-11-10, well past 14 days (Q229)"
+++
OCR for the Linux image (Q69) in place of Windows' own, called as a command (`tesseract <image> - -l rus+eng tsv`).
Research only so far: nothing downloaded or run.

- The 14 OSV hits accepted: models come only from the signed package (or a file pinned by SHA-256), and only txt/tsv
  output is asked for. The image decoders parse untrusted pictures: Debian security updates them.
- **Approved 2026-12-15 (Q71).**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
