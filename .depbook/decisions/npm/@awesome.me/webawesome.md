+++
versions = ["3.15.0"]
scope = "build"
status = "approved"
date = 2026-12-26
+++
The viewer's components. Only `dist-cdn/` is vendored (about 714 files, 3.0 MB, without `translations/`, `react/`,
`ssr/`, typings), checked against its npm integrity; a SHA-256 manifest of every vendored file is checked by a test.

- The nanoid advisories accepted: unreachable, and nothing depends on those element ids being secret.
- Nothing from the internet: `styles/webawesome.css` only, never `themes/awesome.css`; `setIconPath('/static/icons')`
  with local SVGs; the viewer sends `Content-Security-Policy: default-src 'self'`.
- **Approved 2026-12-15 (Q74), this exact version.**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
