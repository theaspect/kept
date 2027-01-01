# plugpoints and OSGi: what is the same, what differs, what to take

**Status: analysis (2026-12-29). Part 1 chosen whole (kept's Q287, D008); Part 2's Declarative Services and Conditions
planned in kept (Q288).** The owner: "давай точно скажем
что вдохновляемся OSGi и если можно проанализируем разницу между нашим и осджиай и сделаем максимально похожим.
затем проанализируем что из осджиай можно нам взять и применить".

plugpoints is inspired by **OSGi** (the OSGi Alliance's, now Eclipse Foundation's, Core and Compendium
specifications, release 8) and by **Eclipse's extension registry**, which runs on OSGi in Equinox. Eclipse gave the
points and their contributions; OSGi gives the services, and the requirements and capabilities that wire plug-ins.
Where plugpoints differs, it is because it lives in one Python process whose plug-ins are the host's own packages,
imported once: no class loaders, no bundles installed or removed while it runs.

## Eclipse and OSGi: two layers, not one

OSGi is a specification (Core: modules with their requirements and capabilities, their lifecycle, the service
registry; Compendium: Declarative Services, Configuration Admin, Event Admin and more), with several
implementations: Equinox, Apache Felix, Knopflerfish, Concierge. Eclipse (the IDE and its rich client platform) runs
on Equinox since Eclipse 3.0 (2004), so each Eclipse plug-in is an OSGi bundle. But Eclipse keeps a mechanism OSGi
never standardised: its **extension registry**, older than its move to OSGi. There the *consumer* declares an
extension point and plug-ins contribute *data* to it (plugin.xml), known before the plug-in runs (it is activated
lazily, when one of its extensions is used); OSGi's services are *live objects* the *provider* registers, found by
name, properties, filter and ranking. Eclipse uses both side by side (Eclipse 4 leans on services, Declarative
Services and injection). plugpoints takes the same two: points and contributions from Eclipse, services,
requirements and capabilities from OSGi.

## Part 1: the same ideas, and where plugpoints differs

| OSGi | plugpoints today | The difference | To make it alike |
| --- | --- | --- | --- |
| **Bundle**: a symbolic name, a version, a manifest, a lifecycle (installed, resolved, starting, active, stopping, uninstalled) | `Plugin(name, title, services, contributes, resources)`, registered as its module is imported; the host's composition says which count and in what order | no version; no lifecycle: a plug-in is in the build or not | a `version` (Semantic Versioning, as Bundle-Version); the states a static build has: **resolved** (its mandatory requirements met) or **unresolved** (with why), as below |
| **Extension registry** (Eclipse): an extension point with its schema, extensions in plugin.xml | `Point(id, type, many, order)`; `contributes={point id: (values,)}`; `undeclared()` finds a contribution to an id nobody declared | the schema is a Python type, the contributions Python values | already alike: nothing to change |
| **Service registry**: a service registered under one or more interface names (`objectClass`) with **properties**; `service.ranking` (an integer, 0 by default: the highest first, then the first registered); `service.id`; looked up by name and an **LDAP filter** over the properties (`(&(language=ru)(strength>=2))`); ServiceReference; events (registered, modified, unregistering); ServiceTracker; factories | `services={name: function}`; `services(name)` every provider in the build's order; `service(name, plugin=None)`; `ask(name, *args, missing)` | no properties, no ranking, no filter; one service per name per plug-in; no reference object; no events (a static build has none to tell) | **a service with properties and a ranking**: `Service(value, ranking=0, properties={})` (a bare value stays as it is: ranking 0, no properties); `references(name, filter=None)` gives `ServiceReference`s (the plug-in, the value, the properties, the ranking), highest ranking first, then the build's order; `services`, `service` and `ask` follow the same order and take the same filter; the filter in OSGi's syntax (RFC 1960's LDAP filters: `=`, `>=`, `<=`, `~=`, presence `=*`, substrings `a*b`, `&`, `\|`, `!`) |
| **Requirements and capabilities** (the generic model of the module layer): a bundle *provides* capabilities, each in a **namespace** with **attributes** (`Provide-Capability: kept.data; type=text:ocr`), and *requires* them with a **filter** (`Require-Capability: kept.data; filter:="(type=text:*)"`), optional (`resolution:=optional`) or many (`cardinality:=multiple`); the **resolver** wires each requirement to its providers, and a bundle whose mandatory requirements find none is not resolved | none: kept carries it as a point of its own (`kept.dataflow`: accepts, produces, publishes, consumes, matched by a `text:` family prefix) | the model, its matching and its checks are the host's, so each host writes them again | **`Capability(namespace, attributes)` and `Requirement(namespace, filter, optional, multiple)`** on a plug-in (`provides=`, `requires=`); `providers(requirement)`: the capabilities that match, with their plug-ins; `unresolved()`: each plug-in's mandatory requirements nothing meets (as `undeclared()` finds a mistyped point); `wiring()`: the plug-ins in an order where each comes after those whose capabilities it requires (a cycle is said, not hidden). A service a plug-in publishes is a capability in the namespace `osgi.service` (`objectClass=<name>`), so "a service nobody publishes" is an unresolved requirement too, as OSGi's resolver says it |
| **Versions** of packages and bundles, and version ranges in requirements (`(&(version>=1.2)(!(version>=2.0)))`) | none | the host and its plug-ins ship together | a plug-in's `version` as an attribute of its identity capability (`osgi.identity`), so a requirement can name a range with the same filters; nothing more |

**Not taken, on purpose:** class loaders and package imports and exports (Python's import system does it); installing,
updating and removing bundles while running, and the events and trackers that follow them (the build is static: a
plug-in in the composition is there from the first lookup to the end); the framework's own lifecycle and start levels.

## Part 2: what else OSGi has that kept could use

| OSGi | What it is | What it would give kept | Where |
| --- | --- | --- | --- |
| **Declarative Services** (Compendium 112): components with references (`1..1`, `0..1`, `0..n`, `1..n`, static or dynamic, with a target filter); a component is **satisfied** when its mandatory references are, and only then activated | a component says what it needs; the runtime says whether it can run and why not | kept says "cannot run here, and why" in four places, each module by hand: the circles (`stage_off`), the Doctor, the health lines, the steps' factories. One component state, satisfied or not with the reason, read by all four | plugpoints: `Requirement` already gives the static part; kept: the runtime part, below |
| **Conditions** (Core 8, the Condition Service): a service `osgi.condition` registered when something holds ("the model is downloaded", "the secret store is unlocked"); a component requires the condition | a requirement on the world, not on a plug-in | the same reasons as a requirement: "the 4B model is downloaded", "Telegram is logged in", "the card is free" are conditions a step requires; its circle and the Doctor read why it is unsatisfied | kept, with plugpoints' services and filters |
| **Configuration Admin and Metatype** (104, 105): a component's configuration by its PID, described by a metatype (each attribute's type, default, range, options, label, description) | settings described once, drawn and validated by generic code | kept has it: a module's `SettingsSection` and its declarations (label, kind, min, max, choices, help) are a metatype; the overlay is its configuration store. Use OSGi's names in the docs, nothing to build | kept (docs) |
| **Event Admin** (113): topics, published and handled by subscribers registered as services | loose notifications | kept's pages poll for changes (`changes.py` counters); an event bus would let a module react to "a message archived", "a file stored" (the translation of a new message as it comes) | built (D011): `Events` sends to the services named `event.handler` (`event.topics`, `event.filter`) and to those subscribed while running; carrying events between processes is the host's (kept: a small SQLite file) |
| **The whiteboard pattern** (Http Whiteboard, 140): a servlet is a service with properties (`osgi.http.whiteboard.servlet.pattern`), the HTTP runtime finds them | contribute instead of register with the consumer | kept does it already with points (routes, pages, stages, settings, card parts): the Eclipse form of the same idea | nothing |
| **The extender pattern** (`osgi.extender`): one bundle reads other bundles' resources (Declarative Services reads their XML) | a module that acts on others' files | kept's web components and card parts, read from each module's `web` folder, are an extender; naming it helps the docs | docs |
| **Remote Services** (100, 122): a service exported by one framework and imported by another, with the same properties | services across processes and machines | kept's planned hub and workers (its 50-DEPLOYMENT: a NAS and a separate AI machine): a "translator" or "picture reader" service offered by another PC, ranked like the local one | later, kept |
| **Log Service** (101) | a logger per bundle | Python's `logging` does it: nothing | nothing |

## Other Python platforms: Envisage and iPOPO (read 2026-12-29)

**Envisage** (Enthought; github.com/enthought/envisage, its `src/envisage/*.py` and docs.enthought.com/envisage):
Eclipse's plug-in model on Traits. Extension points are `List` traits with an id; plug-ins contribute with
`List(contributes_to=id)`; contributions are concatenated in plug-in order, and checked against the point's type
when read. Its service registry takes a protocol, an object or a factory, and properties; `get_services(protocol,
query)` evaluates a Python expression over them, and `ServiceOffer` creates a service lazily. No ranking (the
registration order, which its docs say not to rely on), no requirements between plug-ins.

**iPOPO / Pelix** (github.com/tcalmant/ipopo, branch v3, its refcards and sources): OSGi in Python. Bundles are
modules with OSGi's lifecycle and activators; the service registry has properties, `service.ranking` (sorted by
`(-ranking, service.id)`), LDAP filters, events, factories and prototype scope. Its component model follows
Declarative Services: `@Requires(field, specification, aggregate, optional, spec_filter)`, `@RequiresBest`,
`@RequiresMap`, `@RequiresCondition(field, condition_id)` (a requirement on a `Condition` service filtered by
`osgi.condition.id`; the framework registers the condition `"true"` before any bundle starts), `@Validate` and
`@Invalidate`. A component is INVALID, VALID, VALIDATING, ERRONEOUS (its `@Validate` raised: kept with the error
until retried) or KILLED. `get_instance_details` answers why one is not valid, as plain data: its unsatisfied
requirements (field, specification, filter, optional, aggregate) and its error (type, message);
`get_instances_providing(spec)` lists who would provide a specification, and in which state ("a provider which is
ERRONEOUS is not the same problem as no provider").

**Taken already (D008):**
- A filter compares a value as the property's type: Pelix compares any non-text property to the filter's text by its
  `repr`, so `(flag=true)` misses `True` and `(x=1)` misses `1.0`.
- A list matches by any of its items for every operator: Pelix does it for equality only, so an ordering on a list
  is wrong without a word.
- Attribute names ignore case, as OSGi says (Pelix's do not); `~=` ignores case and spaces (Pelix's only case).
- The highest ranking first, then the build's order, tested both ways (Pelix's docs state the opposite of its code).
- A contribution of the wrong type names the plug-in that gave it (Envisage's error surfaces in the consumer).

**To take, with the host's "satisfied or not, and why" (kept's Q288):**
1. **Conditions as services:** "logged in", "the model is downloaded" registered as a `Condition` service with
   `osgi.condition.id`; a component requires one as any service, by a filter, so one rule decides both. The
   condition `"true"` always exists.
2. **The "why" as plain data:** each unsatisfied requirement (its namespace, filter, optional, multiple), and the
   error (type, message) of one that failed; then **the chase**: for each unmet requirement, who would provide it and
   in which state, so "nobody provides it" is told apart from "its provider is itself unsatisfied or failed".
3. **A third state beside satisfied and unsatisfied: failed** (iPOPO's ERRONEOUS), with its error, kept until
   retried; a circle shows it apart from "waiting".
4. **A filter's helpers** (taken, D009): `Filter.escape(value)` for a value put into a filter (kept builds filters
   from type names), `Filter.all` and `Filter.any` joining several, the empty ones left out.

**Not taken** (a static build in one process): installing, updating or removing bundles while running; service
factories, prototype scope and usage counts; service listeners; iPOPO's rebinding, broadcast proxies, temporal
waits and component locks; Configuration and Event Admin and the shell; Envisage's Traits, its `eval` queries and
its vetoable start and stop events.

**Pitfalls to keep clear of:** a lazily made service started by the code meant to stop it (Envisage #452); a
service's dependencies resolved when its offer is built, which breaks with start order (#453); two providers of a
point taking one, with no warning (#407: `one()` takes the first in the build's order; `ambiguous()` says so, D009);
`@Validate` taken for "check my preconditions" (iPOPO #103: conditions are the way).

## Choices for the owner

The questions are in kept's log (20-QUESTIONS, numbered there): what of Part 1 to build now, in which form; which of
Part 2 to plan.
