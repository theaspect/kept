+++
versions = ["4.2.2"]
scope = "build"
status = "approved"
date = 2026-12-26
[accepted]
"publisher" = { until = 2027-06-26, reason = "Lit moved from its lit-robot token to npm trusted publishing: built by lit/lit's .github/workflows/release.yaml on main, SLSA provenance (checked 2026-12-26, Q229)" }
+++
The viewer's frontend (specs/20-technical/60-FRONTEND.md): vendored by `scripts/vendor_web.py`, each tarball checked
against its npm integrity before extracting, mapped by an import map, no build step. Only the minified production
modules at each package's root with `decorators/` and `directives/`; not `development/`, `node/`, typings or maps.

- **Approved 2026-12-15 (Q74), this exact version.**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
