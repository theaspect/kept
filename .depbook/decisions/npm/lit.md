+++
versions = ["3.3.3"]
scope = "build"
status = "approved"
date = 2026-12-26
+++
The viewer's frontend (specs/20-technical/60-FRONTEND.md): vendored by `scripts/vendor_web.py`, each tarball checked
against its npm integrity before extracting, mapped by an import map, no build step. Only the minified production
modules at each package's root with `decorators/` and `directives/`; not `development/`, `node/`, typings or maps.

- **Approved 2026-12-15 (Q74), this exact version.**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
