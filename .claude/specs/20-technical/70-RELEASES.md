# Releases: versions, builds, upgrades and transitional code

**Status: built (2026-12-15), D076**: `kept.build`, `kept.upgrade`, `kept.transitional` (empty), `kept version`,
`kept upgrade [--check]`, build.json in the app; no question open. The user: "write a spec that all transitional code should live separately;
also we need some kind of build concept so we could know do we need to run migration or not"; "build should conform
to semantic versioning".

## Versions: Semantic Versioning 2.0.0

- **One source:** `pyproject.toml`, `[project] version` (`1.0.0` since the first release, D121). Nothing else spells the version.
- **MAJOR.MINOR.PATCH**, read for kept's data and commands:
  - **PATCH:** fixes; no data format changes.
  - **MINOR:** features; may change a data format, forward only, by a migration this version runs itself.
  - **MAJOR:** drops the upgrade paths from before the previous MAJOR (the transitional code that served them is
    removed), or breaks a command or a setting.
  - Before 1.0.0 (now), MINOR may break things too (SemVer's rule for 0.y.z); upgrades still keep all data.
- **Pre-releases:** `-alpha.N`, `-beta.N`, `-rc.N` (`0.2.0-rc.1`), ordered as SemVer orders them.
- **Build metadata** after `+`: the build's date and commit, `+20261215.a4f9da8`; `.dirty` when the tree had
  uncommitted changes; a run from the source tree is `+dev.<commit>`. Build metadata never changes precedence.

## The build: what a program knows about itself

`kept.build` answers, the same way from the app and from the source tree:

| Field | App (from `app/kept/build.json`, written by `scripts/build_app.py`) | Source tree |
| --- | --- | --- |
| `version` | `0.1.0` | from `pyproject.toml` |
| `build` | `0.1.0+20261215.a4f9da8` | `0.1.0+dev.a4f9da8` (read from `.git`, no git command) |
| `formats` | the version of each data format this build writes | the same, computed |

**Data formats** and how each says its version:

| Format | Version | kept in the data | Upgrade |
| --- | --- | --- | --- |
| `archive` (archive.sqlite, media.sqlite, derived.sqlite) | the schema number | `PRAGMA user_version` | migrations, after a backup |
| `vault` (the secret store) | `vault.FORMAT` | `version` in vault.json | the store's own code |
| `tdlib` (TDLib's database) | TDLib's version (`getOption("version")`, asked without a session) | `kept.json` | TDLib upgrades it itself, one way, when it opens it; the plan notes the change; no copy is kept (Q85: the folder is the login, it exists once; a failure means logging in again) |

`kept version` prints the build and the formats.

## The data's record: who wrote it last

`crucial/kept.json` (per environment, backed up with the rest of `crucial/`): the build that last opened the data
and the formats it left it in:

```json
{"written_by": "0.1.0+20261215.a4f9da8", "formats": {"archive": 32, "vault": 2, "tdlib": "1.8.71"}}
```

## Does an upgrade need to run? The plan

At start (before anything else opens the data), kept compares each format of the data with its own, and makes a
plan, one line per format:

- **the same:** nothing to do;
- **the data's is older:** a migration, listed with what it does and the space its backup needs;
- **the data's is newer:** refused untouched: "this data was written by kept 0.3.0: update kept";
- **unknown** (a format this build has never heard of): refused untouched.

A plan with migrations runs them (each after its backup, D064), then writes `kept.json`. `kept upgrade --check`
prints the plan and changes nothing. The per-format markers stay the authority (an archive's `user_version` is
checked even without `kept.json`); `kept.json` adds who wrote it, and the formats that have no marker of their own.

**Schemas:** `archive.py` holds the *current* schema (`MAIN_SCHEMA`, `MEDIA_SCHEMA`, `DERIVED_SCHEMA`) at
`SCHEMA_VERSION`: a new archive is made at once at the newest version; an older one is migrated. Each schema
change therefore edits the schema *and* adds a migration to the version it makes; a test builds the previous
release's archive (a golden fixture, D064), migrates it, and checks it equals a new one, statement by statement.

## Transitional code lives apart

Code that exists only to move data, settings or files from an older version to the current one is **transitional**:
migrations, format upgrades, renamed settings still read, files moved. Rules:

1. **It lives in `src/kept/transitional/`**, one module per transition, named for what it upgrades and to which
   version: `archive_0033_add_notes.py`, `vault_format_3.py`, `settings_renamed_0_4.py`.
2. **Each module starts with its card:** what it upgrades from and to, the version that introduced it, and the
   condition for removing it ("remove at 2.0.0", "remove when no supported version writes schema < 40").
3. **Only the upgrade plan calls it** (`kept/upgrade.py`, through the registry in `transitional/__init__.py`). No
   other module imports `kept.transitional`; a test enforces it. The rest of the code only knows the current shapes.
4. **The support window (Q84, agreed "for now"):** a version upgrades data written by any earlier version of its own
   MAJOR, and by the last MINOR of the MAJOR before it. At a MAJOR release the modules outside that window are
   deleted, with their tests.
5. **Before the first release there is none**: development data was upgraded once and its code removed
   (2026-12-15: the data move, the login vault, 32 migrations, the old OCR setting).

## Publishing a release (planned, 2026-12-18)

The user: "we will publish releases with versions and description". Releases go to the public repository
`theaspect/kept` on GitHub (Q137), one per version:
- **The tag** `vMAJOR.MINOR.PATCH` (pre-releases `v0.2.0-rc.1`) on the commit the version was built from, for every
  published version and only those (the user: "i want tags for each published version"), pushed with the release;
  `pyproject.toml` says the same version in that commit.
- **The asset:** `kept-<version>-<commit>-win64.zip` from `scripts\build.cmd` on a clean tree (its build metadata without
  `.dirty`), every test passing. Its SHA-256 is listed in the description.
- **The description:** what changed for the user since the previous release (new, changed, fixed), whether the data
  is upgraded on first start (the upgrade plan, above) and anything to do before (stop running jobs, close kept),
  and known problems. Written for someone who reads no code; no decision numbers.
- A GitHub pre-release for `-rc` and `-beta` versions; the newest stable one is marked latest.
- **Reproducible** (D124): the tag builds again to the same zip, byte for byte: the commit's time is the build's
  only clock, the zip is written in one order with fixed stamps, every binary is linked without time stamps from a
  fixed drive. `scripts/reproduce.py` proves it (proven on 2026-12-18: a new clone built from nothing gave the same SHA-256);
  run it before publishing. GitHub's runner builds the same bytes as this PC (D223, checked 2026-12-27): LF sources,
  the same MSVC, one computer name for cl, no compiler path in OpenSSL ([BUILD.md](../../../BUILD.md#the-same-bytes-from-the-same-tag)).
- **The script** `scripts/publish.py` does it all, the same way every time: with no option it checks (pushed master,
  a new SemVer version with no tag, `releases/<version>.md` written) and builds (every test), then says what it
  would publish; `--draft` makes a draft release to review on GitHub; `--publish` tags and pushes the tag, and
  GitHub's CI (D175, D178) builds that commit and publishes the release from its own zip (`publish.py
  --ci-release`: the tag must be this version's, the zip this commit's). The description is the notes file with a
  Checksum section (the zip's SHA-256, and how to check a download); after creating the release the script reads
  the description back and fails if the hash is not there.
- The first release is 1.0.0 (D121); Claude proposes each next number by the rules above.
- **Checking for a newer release** (D123): only when asked (the Status page's button, `kept version check`), from
  GitHub's API (`releases/latest`), compared by SemVer; the answer proposes the zip and how to put it in place.
