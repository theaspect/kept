+++
repository = "https://github.com/tesseract-ocr/tesseract"
registry = "https://tracker.debian.org/pkg/tesseract"
feeds = []
publisher = "tesseract-ocr (begun at HP, then Google; community-maintained)"
license = "Apache-2.0"
reviewed = "5.5.0-1+b1"
checked = 2026-12-15
+++
OCR. The repository since 2014, 77.9k stars; 2-3 active maintainers (stweil 2,696 commits, zdenop 1,467, egorpugin 982).

- Debian trixie's `5.5.0-1+b1` (upstream 5.5.0, 2024-11-10); models `tesseract-ocr-rus` and `-eng` `1:4.1.0-2`
  (tessdata_fast, about 4 MB each, 2021-02-16, Apache-2.0). Upstream 5.5.5 is of 2026-11-26.
- OSV (Debian:13, 5.5.0-1): 14 hits, fixed in 5.5.4-1, not yet rated by Debian: 13 are crafted `.traineddata` model
  files (out-of-bounds write, crash); CVE-2026-119338 is in the PAGE XML renderer.
- Pulls in: libtesseract5, libleptonica6 with the image decoders (libpng, libjpeg, libtiff, libwebp, libopenjp2, libgif),
  libarchive, libcurl, ICU, cairo, pango, harfbuzz, fontconfig, glib.
