# Decisions

Newest on top. Each says what was decided and why, naming the rejected alternative. The first seven were taken while
plugpoints was carved out of kept, and come from kept's log (its D218 and questions Q219 to Q227).

## D011 — Events, as OSGi's Event Admin (2027-01-01)

kept's pages showed counts that had changed elsewhere (kept's Q315, Q316: "похоже счетчикам тоже нужна шина
событий"). `Events` is Event Admin's synchronous half (`sendEvent`): handlers published as services named
`event.handler` with `event.topics` and `event.filter`, as OSGi's whiteboard of `EventHandler`s, and handlers
subscribed while running (a page's connection comes and goes). A handler that raises is logged; the sender never
sees it.
*Why:* a host that carries events between its processes delivers them on a thread of its own already; an asynchronous
`post` here would add a second queue and thread to what the host has. Rejected: handlers as services only (what
comes and goes while running would have to register plug-ins); events in the host alone (every host would write the
topic matching and the ordering again).

## D010 — A trial gives back the plug-in it stood in for (2026-12-29)

A test's `trial(Plugin("x", ...))` named like kept's X module replaced it for the test's length, then `forget`
took the name out for good: every test after it found no X module (35 of them failed in kept's suite). A trial now
keeps what stood under each name (the plug-in, its package, whether it was a trial) and puts it back after.
*Why:* a made-up plug-in named like a real one is an easy slip, and its harm reached far from it. Rejected: refusing
a trial named like a plug-in of the build (standing in for one is a fair thing for a test to do).

## D009 — Filter helpers and the ambiguity check, after iPOPO and Envisage (2026-12-29)

From [30-OSGI](30-OSGI.md)'s reading of iPOPO and Envisage (the owner: "делай помощников и проверку поставщиков"):
`Filter.escape(value)` (iPOPO's `escape_LDAP`: a host building filters from names must not have a star or a
parenthesis read as syntax), `Filter.all` and `Filter.any` (iPOPO's `combine_filters`: empty ones left out, each
checked), and `Registry.ambiguous()` (Envisage's #407: two providers where one is used, the second never read, with
no word).
*Why:* each is a mistake those projects' users met. Rejected: a warning when `one()` reads an ambiguous point (it is
read often; a check the host's tests run says it once).

## D008 — After OSGi as well: ranked services with properties, requirements and capabilities, versions (2026-12-29)

The owner (kept's Q286, Q287): "давай точно скажем что вдохновляемся OSGi… сделаем максимально похожим", "всё,
старый помечай депрекайтед и планируй удаление после полной миграции". Part 1 of [30-OSGI](30-OSGI.md), built:
- **Services as OSGi's:** `Service(value, ranking=0, properties={})`, any number under one name per plug-in;
  `references(name, filter)` gives `ServiceReference`s, the highest ranking first, then the build's order;
  `services`, `service` and `ask` follow that order and take the same filter, in OSGi's LDAP syntax (RFC 1960).
- **Requirements and capabilities:** `Capability(namespace, attributes)`, `Requirement(namespace, filter, optional,
  multiple)` on a plug-in (`provides`, `requires`); every plug-in provides `osgi.identity` (its name, its version)
  and an `osgi.service` capability per service; `providers(requirement)`, `unresolved()`, `ordered()`.
- **A version** per plug-in (Semantic Versioning, `Version`), comparable in filters.
- **Deprecated:** a bare value in `services` (not a `Service`): it still works as `Service(value)`, with a
  DeprecationWarning naming the plug-in. Removed in the first release after kept, its one user, has moved every
  service to `Service` (planned: 0.3.0).
*Why:* the requirements and the ranking were being written again by the host (kept's dataflow, its producers'
strength), and OSGi has the names and the semantics for them. Rejected: simpler filters (a dict of attributes),
which would have been plugpoints' own dialect; removing the bare form at once (kept has dozens of services).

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
