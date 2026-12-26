---
name: depbook
description: Look up, record or refresh what we know and decided about a third-party dependency (library, plugin, tool, GitHub Action, model). Use before adding or bumping a dependency, when asked whether one is approved, safe or too new, to set a reminder about one, and after the user approves or rejects one.
---

# depbook

One small file per package, in two halves:
- **Facts** hold no secrets: publisher, license, advisories. Each project has its own copy, and takes newer ones from
  other projects.
- **Decisions** are this project's own: approved versions, reasons, reminders. They never leave the project.

Run `python .claude/skills/depbook/depbook.py <command>` from anywhere in the project (Python 3.11+). Never read the
whole `.depbook/` folder, and never edit a file's `+++` header by hand: commands do both.

Packages: `npm:@scope/name`, `maven:group:artifact`, `pypi:name`, `github:owner/action`, `generic:ffmpeg`. Add
`@version` where a command needs one.

## Commands

**Look up**

| Command | Answers |
| --- | --- |
| `check npm:vite@7.3.8` | Is this version approved, old enough and free of advisories? Exit 0 fine, 1 no, 2 can't tell |
| `show npm:vite` | The decision and the facts |
| `list [text]` | One line per package, only those containing the text |
| `advisories [npm:vite@7.3.7 ...]` | What each source says. Without a package: every `reviewed` version here |
| `stale` | Reminders that are due, old facts, waiting proposals, expired acceptances. By date, offline |

**Decide**

| Command | Does |
| --- | --- |
| `add npm:vite@7.3.8 --versions "~7.3.8" --scope build --why "..."` | Starts a `proposed` decision, and its facts if nobody has them. Scope: `build` (committed), `tool` (on a developer machine), `temporary` |
| `approve npm:vite [--versions "~7.3.8"] [--why "..."]` | Records the user's yes |
| `reject npm:vite "reason"` | Records the user's no. Keep it, so nobody proposes the package again |
| `accept npm:vite GHSA-... "reason" [--until 2027-02-01]` | This advisory doesn't count for us, up to that day |
| `early npm:vite@7.3.9 "reason"` | This version skips the waiting time |
| `remind npm:vite 2027-01-10 "8.5 is old enough, take it"` | `stale` shows it from that day on |
| `set npm:vite license=MIT checked=today` | Changes fields, listed below |
| `remove npm:vite` | Forgets it in this project. Others keep their facts |

`accept`, `early` and `remind` take it back with `--drop`: `remind npm:vite 2027-01-10 --drop`.

**Share and set up**

| Command | Does |
| --- | --- |
| `sync [--dry-run]` | Takes newer facts from the other projects, and exchanges them with the shared ones |
| `take npm:vite rc` | Replaces our facts with that source's, whatever changed here |
| `repos` | The projects and shared facts this machine knows, and which this project may read |
| `repos add <folder>`, `repos remove <name>` | Watches a project, or stops |
| `share work [--public]` | Keeps the group's shared facts in the home folder |
| `config [name=value ...]` | Shows or changes this project's settings, listed below |
| `install <project> [--group work]` | Copies depbook into another project |
| `update [--ref <tag or commit>] [--clone <folder>]` | Replaces this copy of depbook with GitHub's latest, that version, or a local clone's |

**Fields for `set`.** For a list, repeat the name: `feeds=<url> feeds=<url>`.
- Facts: `repository`, `registry`, `feeds`, `publisher`, `license`, `reviewed` (the version looked at), `checked` (when).
- Decision: `scope`, `min_age_days` (this package's own waiting time), `versions` (makes it `proposed` again).

**Versions** use the ecosystem's notation: `[2.19.0, 2.20)`, `~1.4.0`, `^1.4.0`, `>=1.4,<1.5`, or an exact version, commit
or digest.

**The text below the header** is yours to edit in the file:
- `.depbook/book/npm/vite.md`: project age, maintainers, downloads, what it pulls in, provenance, install scripts,
  what each advisory lets an attacker do.
- `.depbook/decisions/npm/vite.md`: why we use it, why this range, how its advisories reach us, the ticket.

## Rules

- **Only the user approves.** Run `approve`, `reject`, `accept`, `early` and `config` only on their word. Facts approve
  nothing.
- **No secrets in facts.** No project names, tickets, callers or configuration, whatever the group.
- **`check` doesn't cover what the package pulls in.** Run `advisories` on those too.
- **Update depbook only when the user asks.** Show them the diff before anything runs the new script.
- **Keep only what is true now.** Rewrite outdated text instead of adding to it. For the past: `git log -p <file>`.

## Adding or bumping

1. `show` it. Another project may already have the facts.
2. New here: `add` it. Look up what is missing or old, `set` the fields with `checked=today`, and write the text.
3. `check` the version. Show the user the analysis and stop.
4. On their yes: `approve`, then `sync --dry-run`, then `sync`.

A bump that should wait gets a `remind` with the date it can land.

## Waiting time

A release must be `min_age_days` old (14), since a hijacked one is usually caught within days. `check` asks npm, PyPI,
Maven Central or GitHub Releases for its date.
- **Critical fixes wait less:** `critical_age_days` (3), when OSV says this very version fixes a critical advisory. The
  project's own feed can't shorten the wait: whoever hijacks a project could write it.
- **Can't wait at all:** ask the user, then `early`.
- **No date found** (a `generic:` item, a commit): look it up, tell the user, then `early` with what you found.

## Advisory sources

`check` and `advisories` ask every source and show each one's answer. They never settle a contradiction:
- **OSV:** npm, Maven and PyPI. It can lag weeks behind a project, or never list its advisory.
- **The project's own feed:** the Security tab of the GitHub `repository`. When advisories are published in another
  repository, add it to `feeds` as `https://github.com/owner/repo`. An action's feed is its own repository.
- **Any other page** in `feeds`, such as https://tomcat.apache.org/security-9.html, is printed as "read by hand". Read it.

How to read the answer:
- **One source saying "affected" is enough** for exit 1, even when the others don't list it.
- **`SOURCES DISAGREE`:** find out who is right. Read the advisory, compare the `changed` dates, and check that the code
  it names is in our version. Tell the user. If it doesn't affect us, propose an `accept`, with the evidence.
- **"No answer", "publishes no advisories there" and "name other packages" aren't clean.** For the last, ask about the
  modules we use (`io.netty:netty-handler`, not `netty-bom`).
- Set `GITHUB_TOKEN` if GitHub refuses: without one it allows 60 calls an hour.

## Refreshing

Run `stale` and `advisories`. For what they list, or on request: look the facts up again. If something that matters
changed (advisories, maintainers, license, archived), rewrite it and tell the user. Then `set checked=today` and `sync`.

## Sharing facts

Each project's facts are in its own repository. `~/.depbook` on this machine says where else to look:

| `~/.depbook` is | `sync` |
| --- | --- |
| a file, the list of projects (`repos add`) | takes facts checked later than ours from those projects. It never writes to them |
| a folder (`share <group>`) | also exchanges facts with the group's shared ones, `~/.depbook/<group>/book/`, both ways |

- **Groups keep personal and work apart.** Each project says its own: `config group=work`. It takes facts from its group
  only, and from other groups' projects that say `config public=true`. A project isn't public unless it says so. Never
  make a work project public without the user's word.
- **depbook doesn't run git.** It reads the projects as they are checked out here. The user commits the changes.
- **Newer means a later `checked`.** After changing facts, always `set checked=today`, or nobody takes them.
- **Conflicts:** `sync` leaves an entry alone when a newer one exists but ours changed too, or when the shared one was
  removed. `take` theirs, or merge theirs into ours and `set checked=today`.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `group` | none | Whose facts this project shares, such as `work` or `personal` |
| `public` | false | Whether other groups may take this project's facts |
| `min_age_days` | 14 | How old a release must be |
| `critical_age_days` | 3 | The same, when it fixes a critical advisory |
| `stale_days` | 182 | Facts older than this are stale |
| `proposed_days` | 14 | A proposal waiting longer than this is stale |
| `update_from` | `theaspect/depbook` | The GitHub repository `update` reads |
| `osv_urls` | `https://api.osv.dev` | OSV databases, all asked. A mirror or private one must speak OSV's API |
| `osv_ecosystems` | npm, maven, pypi | More to ask OSV about: `config osv_ecosystems=cargo:crates.io` |
