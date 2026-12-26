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
| `check npm:vite@7.3.8` | Is this version approved, old enough, free of advisories and of signs of a hijack? Exit 0 fine, 1 no, 2 can't tell |
| `show npm:vite` | The decision and the facts |
| `list [text]` | One line per package, only those containing the text |
| `advisories [npm:vite@7.3.7 ...]` | What each source says. Without a package: every `reviewed` version here. What this project accepted is marked, and doesn't count |
| `advisories --used` | The same for every version the project uses, with all it brings along |
| `stale` | Reminders that are due, old facts, waiting proposals, expired acceptances. By date, offline |

**Check the whole project** (same exit codes)

| Command | Answers |
| --- | --- |
| `audit [--no-gradle]` | Is everything the project uses approved? Are its GitHub Actions pinned by commit? |
| `lint` | Are the files in `.depbook/` in order: headers, ranges, missing facts, TODOs, secrets, licenses? Offline |

**Decide**

| Command | Does |
| --- | --- |
| `add npm:vite@7.3.8 --versions "~7.3.8" --scope build --why "..."` | Starts a `proposed` decision, and its facts if nobody has them. Scope: `build` (committed), `tool` (on a developer machine), `temporary` |
| `suggest [npm:vite ...] [--copy]` | Who has facts on what this project uses without a decision. `--copy` proposes it here with those facts |
| `approve npm:vite [--versions "~7.3.8"] [--why "..."]` | Records the user's yes |
| `reject npm:vite "reason"` | Records the user's no. Keep it, so nobody proposes the package again |
| `accept npm:vite GHSA-... "reason" [--versions "~7.3.8"] [--until 2027-02-01]` | This advisory, or warning of `check`, doesn't count for us, in those versions, up to that day |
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
| `help [command]`, `--version` | The options of a command, and which depbook this is. `git log --find-object=<blob>` in its repository finds the commit |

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
- **`check` doesn't cover what the package pulls in.** Once it is in a lock file or a Gradle build, `advisories --used`
  does. Before that, run `advisories` on those too.
- **Never run Gradle past `audit`.** When it says Gradle was not run, settle what it names first. `--run-gradle` only on
  the user's word, and not in CI.
- **Update depbook only when the user asks.** Show them the diff before anything runs the new script.
- **Keep only what is true now.** Rewrite outdated text instead of adding to it. For the past: `git log -p <file>`.

## Adding or bumping

1. `suggest npm:vite`: when another project has the facts, propose with those, and only `check` has to run again. For all
   that `audit` calls undecided at once: `suggest`, then `suggest --copy`. It never shows what the other project decided,
   and the user still has to say yes here. When it names a project it didn't ask, offer the user to `repos add` it.
2. New here: `add` it. Look up what is missing or old, `set` the fields with `checked=today`, and write the text.
3. `check` the version. Show the user the analysis and stop.
4. On their yes: `approve`, then `sync --dry-run`, then `sync`.
5. Once the project uses it: `audit`, `advisories --used` and `lint`.

A bump that should wait gets a `remind` with the date it can land.

## What the project uses

`audit` and `advisories --used` read:
- **npm:** `package.json`, and the lock file of npm, yarn or pnpm.
- **Python:** `pyproject.toml`, `requirements*.txt`, and `uv.lock`, `poetry.lock`, `pdm.lock` or `pylock.toml`. A
  requirements file counts as a lock file when every line has a `--hash`, or when pip-compile wrote it from an `.in`.
- **Gradle:** build files, version catalogs and the wrapper. Those don't say which versions a build gets: a BOM or a
  conflict decides. So depbook also runs `gradlew` with a script of its own, which changes nothing in the project.
- **GitHub Actions:** workflows and `action.yml`. `approve` both the version and the commit.

### Running Gradle safely

**Gradle runs code just to list versions:** the plugins, the build files and `buildSrc`. That code can do whatever the
user can, such as read `~/.ssh`. So depbook first makes sure that:
- all that the build files name is approved, and they run no script from the web;
- `gradle-wrapper.properties` has a `distributionSha256Sum`, and `gradle-wrapper.jar` is the one Gradle published.

Otherwise it doesn't run Gradle, says why, and exits with 1 or 2. When it runs, Gradle gets no environment variables but
the harmless ones (more with `config gradle_env=REPO_PASSWORD`), leaves no daemon behind, and must respect the checksums
in `gradle/verification-metadata.xml` if the project keeps them.

**What that doesn't cover:** code in the project itself, what an approved plugin brings along, and secrets in files. So:
- **Tokens in `~/.gradle/gradle.properties`:** Gradle hands them to every build, and filtering the environment doesn't
  change that. If you know of any there, tell the user, without printing them: they are safer elsewhere, and a token that
  must stay should only be able to read packages.
- **Code nobody has reviewed** (a stranger's pull request, a project just cloned): `--no-gradle` only. Or run it in a
  container or a throwaway machine, with no secrets and no home folder mounted.
- **A new plugin:** get its approval first, and `check` it, before any Gradle command, not only depbook's. An IDE that
  opens the project runs Gradle too.
- **For more certainty** propose Gradle's dependency verification to the user: with checksums, a changed plugin fails.

`--no-gradle` reads the files only. `--offline` keeps Gradle to what it has already downloaded, and skips the check of
the wrapper's jar. `--run-gradle` runs it in spite of everything above.

Only what the project declares needs a decision. What comes along needs none, but a rejected package is reported there
too. To `accept` an advisory on one, `add` it first.

Not read: hidden and build folders, submodules, and what `audit_ignore` names, such as test fixtures. A file depbook
can't read is reported, never skipped in silence.

## Waiting time

A release must be `min_age_days` old (14), since a hijacked one is usually caught within days. `check` asks npm, PyPI,
the `maven_urls` or GitHub Releases for its date.
- **Critical fixes wait less:** `critical_age_days` (3), when OSV says this very version fixes a critical advisory. The
  project's own feed can't shorten the wait: whoever hijacks a project could write it.
- **Can't wait at all:** ask the user, then `early`.
- **No date found** (a `generic:` item, a commit): look it up, tell the user, then `early` with what you found.

## Warnings

`check` also compares the release with the one before it, and looks at the project's GitHub repository. A warning gives
exit 2, `yanked` and `quarantined` 1. Find out why, tell the user, and only on their word: `accept npm:vite publisher
"..." --versions 7.3.9`. Without `--versions` it holds for later versions too.

| Warning | Meaning |
| --- | --- |
| `install-script` | Installing runs code that the version before didn't. Read it. This is how npm worms spread |
| `publisher` | npm: somebody who published none of the earlier versions |
| `provenance` | The version before proved which source and build made it, this one doesn't |
| `yanked`, `quarantined`, `deprecated` | Its authors or the registry took it back, or advise against it |
| `archived`, `abandoned` | Nobody fixes it any more, or nobody has pushed for `abandoned_days` |
| `moved` | The repository has another owner or name |
| `license` | Not the one in our facts |

Maven repositories publish none of the first four. No warning isn't proof that a release is good.

## Advisory sources

`check` and `advisories` ask every source and show each one's answer. They never settle a contradiction:
- **OSV:** npm, Maven and PyPI by version, `github:` by commit: the version itself, or the one its tag points to. "Lists
  nothing for commit" isn't clean: it says that about repositories it doesn't know too. OSV can lag weeks behind a project, or never list its advisory.
- **The project's own feed:** the Security tab of the GitHub `repository`. When advisories are published in another
  repository, add it to `feeds` as `https://github.com/owner/repo`. The feed of a `github:` package is its own
  repository, and every advisory there counts. When one lists several packages, only the lines that name ours or none do.
- **Any other page** in `feeds`, such as https://tomcat.apache.org/security-9.html, is printed as "read by hand". Read it.

How to read the answer:
- **One source saying "affected" is enough** for exit 1, even when the others don't list it.
- **`SOURCES DISAGREE`:** find out who is right. Read the advisory, compare the `changed` dates, and check that the code
  it names is in our version. Tell the user. If it doesn't affect us, propose an `accept`, with the evidence.
- **How long an `accept` holds follows from its reason.** What we saw in one version ("the code isn't in this commit") gets
  `--versions` with that version, as the output writes it. A later one shows `[accepted only for ...]` and counts until
  somebody looks again. How we build or use it ("the server is never built") can stay open: name the setting in the
  reason, and drop the `accept` when that changes.
- **"Is accepted, but doesn't affect":** a source names the fix and says this version is fine, so the `accept` only
  hides what may come back. Propose to `--drop` it. Nothing is said about one without a fix, or that no source lists.
- **"can't tell from its range and fix":** the range can't be read, or it ends before the version while the fix is newer
  still, such as `< b7437` with a fix in `b7824`. Or it ends with `<= 1.5` and names no fix: that may only be the last
  version somebody tried. Read the advisory: the range is often wrong. A range
  without an end ends at its fix. For a `github:` package whose fix is a commit, GitHub is asked whether our version has
  it in its history. "Is not in the history" doesn't mean affected: the fix may be there as another commit. Look.
- **"No answer", "publishes no advisories there" and "name other packages" aren't clean.** For the last, ask about the
  modules we use (`io.netty:netty-handler`, not `netty-bom`).
- **"No registry has ..." isn't clean:** OSV says "none" about a misspelled name too. A package from a private registry
  gets it as well: OSV can't know it.
- Set `GITHUB_TOKEN` if GitHub refuses: without one it allows 60 calls an hour.

## Refreshing

Run `stale` and `advisories --used`. For what they list, or on request: look the facts up again. If something that matters
changed (advisories, maintainers, license, archived), rewrite it and tell the user. Then `set checked=today` and `sync`.

### On a schedule

An advisory can appear on a day when nobody pushes, so a project needs both: `lint` and `audit` on each pull request, and
`advisories --used` and `stale` every week. When a project on GitHub has no such workflow, propose this one to the user,
as `.github/workflows/dependencies.yml`, and add it on their yes:

```yaml
name: Dependencies
on:
  schedule:
    - cron: "17 6 * * 1" # Mondays, UTC
  workflow_dispatch:
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-24.04
    timeout-minutes: 20
    env:
      GITHUB_TOKEN: ${{ github.token }} # without it the runners share 60 calls an hour
    steps:
      - uses: actions/checkout@<approved commit> # <its version>
      - name: Advisories on everything in use
        run: |
          code=0
          python3 .claude/skills/depbook/depbook.py advisories --used || code=$?
          if [ "$code" = 2 ]; then
            echo "::warning::Some of it couldn't be checked: read the log"
            exit 0
          fi
          exit "$code"
      - name: Facts to look up again
        if: ${{ !cancelled() }}
        run: python3 .claude/skills/depbook/depbook.py stale
```

- **The checkout is a dependency too:** use the commit this project has approved, or `add` it and wait for the yes.
- **Exit 2 only warns here,** since it often stays: many actions and C libraries publish no advisories anywhere. Always red,
  the run would be ignored. Where `advisories --used` exits with 0 today, leave that part out, and 2 fails the run as well.
- **Gradle** runs here too, with its rules above, and needs the project's JDK in `JAVA_HOME`. The runner has several, such as
  `JAVA_HOME_21_X64`: put `JAVA_HOME="$JAVA_HOME_21_X64"` before the command.
- **After the push** start it once by hand, on the Actions page or with `gh workflow run dependencies.yml`, and read its log.
  GitHub mails a failure to whoever last changed the schedule, and stops it in a public repository after 60 quiet days.
- **Without GitHub Actions,** use the scheduler of that CI. Without any CI, propose a weekly reminder instead.

When a run fails: `check` what it lists, look at the advisory, and propose an update or an `accept` to the user.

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
| `maven_urls` | Maven Central, Gradle's plugin portal | Where to look for a release's date, such as https://repo.gradle.org/gradle/libs-releases. Give them all |
| `audit_ignore` | none | Files and folders `audit` leaves out: `config audit_ignore=src/test/fixtures` |
| `gradle_plugins` | Kotlin's | Under which package a plugin is decided: `config gradle_plugins=com.x.id:com.x:x-gradle`. Else `com.x.id:com.x.id.gradle.plugin` |
| `gradle_env` | none | Environment variables Gradle gets besides the harmless ones: `config gradle_env=REPO_PASSWORD` |
| `pin_actions` | true | Whether `audit` wants GitHub Actions pinned by commit |
| `abandoned_days` | 730 | See `abandoned` above |
| `licenses` | all | Those `lint` allows, by SPDX name: `config licenses=MIT licenses=Apache-2.0` |
| `private_words` | none | Regular expressions `lint` looks for in facts, such as ticket numbers and project names |
