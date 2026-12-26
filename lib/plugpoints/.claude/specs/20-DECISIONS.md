# Decisions

Newest on top. Each says what was decided and why, naming the rejected alternative. The first seven were taken while
plugpoints was carved out of kept, and come from kept's log (its D218 and questions Q219 to Q227).

## D007 — Published on PyPI by trusted publishing, on a tag, after the owner's approval (2026-12-26)

A pushed tag `v<version>` runs `publish.yml`: it checks the tag against the version in `pyproject.toml`, tests, builds,
and waits in the `pypi` environment for the owner's approval before `publish.py` uploads. No token is stored anywhere.
Amended 2026-12-26: a pushed tag starts it, no longer a GitHub release (the first version of the workflow).
*Why:* no secret to leak, and nothing reaches PyPI that the owner didn't look at. Rejected: an API token in the
repository's secrets.

## D006 — The standard library only, for the package, its build and its upload (2026-12-26)

plugpoints imports nothing but the standard library and nothing of the projects that use it; a test checks both.
`build_backend.py` is its PEP 517 backend and build script, `publish.py` its upload, both standard library.
*Why:* using it, building it or publishing it downloads nothing. Rejected: a build backend and an upload tool from PyPI,
each one more supply chain to watch.

## D005 — The usual `src/` layout, laid out for PyPI, Apache-2.0 (2026-12-26)

`src/plugpoints/`, its tests, a README and the build; the license is Apache-2.0, like kept's (kept's Q226, Q227).
*Why:* publishing on PyPI is the target, and the `src/` layout is what its tools expect. Rejected: the package at the
repository's top, which would have left kept's path to it unchanged.

## D004 — A repository of its own, carried in kept as a git subtree (2026-12-26)

theaspect/plugpoints is its home; kept holds it at `lib/plugpoints/` as ordinary files, changed and committed in kept,
sent with `git subtree push --prefix=lib/plugpoints plugpoints master` and taken back with `git subtree pull`
(kept's Q225).
*Why:* one commit per change, and kept's build (`git archive`) takes it as it is. Rejected: a submodule, which needs two
commits per change and which `git archive` skips; a package inside kept until a second project uses it (kept's Q219,
replaced at once by its own repository).

## D003 — Python only (2026-12-26)

plugpoints declares and finds Python contributions; browser files stay with the project that serves them (kept's Q224).
*Why:* kept keeps its own loaders of browser files, so nothing needed a browser half yet. Rejected, for now: a JavaScript
loader for any point's browser files too.

## D002 — Named plugpoints (2026-12-26)

*Why:* it names both halves of Eclipse's model, and it was free on PyPI (kept's Q223). Rejected: extpoints, plugboard
and patchbay, weighed and liked less; switchboard, taken; outlets, which reads backwards; sockets, which clashes with
Python's `socket`.

## D001 — Extension points are declared by their consumers, as in Eclipse's platform (2026-12-26)

A consumer declares an extension point: its id, the type of its contributions, one or many, their order. A module
contributes to it by the point's id and never imports its consumer. The platform itself knows no point.
*Why:* in kept's registry every extension point was a field of the core's Manifest dataclass (about 35), so every new
point changed the core. Rejected: extracting only the engine and keeping the points as fields, since every new point
would still change the core.
