# Copyright 2026 theaspect
# SPDX-License-Identifier: Apache-2.0
"""depbook: what we know about each dependency, and what each project decided about it.

In each project:  .depbook/book/npm/vite.md       facts, which other projects may take
                  .depbook/decisions/npm/vite.md  decisions, which never leave it
                  .depbook/config.toml            settings
In the home folder, ~/.depbook is one of:
                  a file                          the projects to watch for newer facts
                  a folder                        the same in repos.toml, and shared facts in <group>/book/npm/vite.md

Python 3.11+, standard library only. SKILL.md says how to use it.
"""

import argparse
import base64
import datetime
import email.utils
import functools
import hashlib
import http.client
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import typing
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import Path

OK, NO, UNSURE = 0, 1, 2  # exit codes; UNSURE is also argparse's code for a usage error
HERE = Path(__file__).resolve().parent
VERSION = "0.3.0"  # the same as in pyproject.toml, which projects don't get
TOOL = ("depbook.py", "SKILL.md", "LICENSE")  # what install and update copy into a project
TOOL_FOLDER = ".claude/skills/depbook"
GITHUB_API = "https://api.github.com/"
Table = dict[str, typing.Any]  # what TOML and JSON give
Keyed = tuple[str, str]  # a key and a version

# A project's settings, changed with the config command; its ecosystems are added to the ones here
CONFIG = {
    "group": "",  # such as work or personal: facts stay within the group
    "public": False,  # whether projects of other groups may take this one's facts
    "min_age_days": 14,  # a release waits this long: a hijacked one is usually caught within days
    "critical_age_days": 3,  # the shorter wait of a release that fixes a critical advisory
    "stale_days": 182,  # a package's facts are looked up again after this
    "proposed_days": 14,  # a proposal waits this long for a yes or a no
    "update_from": "theaspect/depbook",  # the GitHub repository update reads
    "osv_urls": ["https://api.osv.dev"],  # every one is asked; each must speak OSV's API
    # Our ecosystem -> OSV's name for it. No GitHub Actions: asked on 2026-12-26 about tj-actions/changed-files 45.0.7,
    # a hijacked release, OSV answered with nothing. The action's own feed has it
    "osv_ecosystems": {"npm": "npm", "maven": "Maven", "pypi": "PyPI"},
    "audit_ignore": [],  # files and folders whose dependencies aren't the project's, such as test fixtures
    "gradle_env": [],  # environment variables Gradle gets beside GRADLE_ENV, such as a private repository's password
    "gradle_plugins": {},  # a plugin's id -> the group:artifact it is decided under
    "maven_urls": ["https://repo1.maven.org/maven2", "https://plugins.gradle.org/m2"],  # asked in turn for dates
    "abandoned_days": 730,  # check warns when nobody has pushed to the project's repository for this long
    "licenses": [],  # those lint allows; empty allows all
    "private_words": [],  # regular expressions lint looks for in facts, such as ticket numbers and project names
    "pin_actions": True,  # whether audit wants GitHub Actions pinned by commit
}

# What the set command may change, by the file it is in. A field's example value gives its type
FACT_FIELDS = {
    "repository": "",
    "registry": "",
    "feeds": [],
    "publisher": "",
    "license": "",
    "reviewed": "",
    "checked": datetime.date.min,
}
DECISION_FIELDS = {"versions": [], "scope": "", "min_age_days": 0}
DECISION_HEADER = DECISION_FIELDS | {"status": "", "date": datetime.date.min, "accepted": {}, "remind": {}, "early": {}}
SCOPES = ("build", "tool", "temporary")


class DepbookError(Exception):
    """A problem the user can fix; printed without a traceback."""


# --- Packages and files


def parse_package(text: str) -> tuple[str, str | None]:
    """'npm:vite@7.3.8' -> ('npm/vite', '7.3.8'); the version is None when there is none."""
    ecosystem, _, name = text.partition(":")
    at = name.rfind("@")
    version = None
    if at > 0:  # an @ at 0 is an npm scope
        name, version = name[:at], name[at + 1 :]
    ecosystem = ecosystem.lower()
    if ecosystem == "maven":
        name = name.replace(":", "/")
    if ecosystem == "pypi":
        name = re.sub(r"[-_.]+", "-", name).lower()
    key = f"{ecosystem}/{name}"
    parts = key.split("/")
    # Each part becomes a folder or file name, so nothing that could leave the book
    if len(parts) < 2 or version == "" or any(not re.fullmatch(r"@?\w[\w.+~-]*", part) for part in parts):
        raise DepbookError(
            f"Not a package: {text}. Write npm:vite, maven:group:artifact or pypi:ruff, "
            "with @version where one is needed"
        )
    return key, version


def parse_release(text: str) -> tuple[str, str]:
    key, version = parse_package(text)
    if not version:
        raise DepbookError(f"Which version? Write {text}@<version>")
    return key, version


def name_of(key: str) -> str:
    """The package's name as its registry and the advisories write it."""
    ecosystem, name = key.split("/", 1)
    return name.replace("/", ":") if ecosystem == "maven" else name


def entry(folder: Path, key: str) -> Path:
    return folder / f"{key}.md"


def keys(folder: Path) -> list[str]:
    return sorted(path.relative_to(folder).as_posix()[:-3] for path in folder.rglob("*.md"))


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")  # universal newlines, so CRLF checkouts compare equal


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def load_toml(path: Path, text: str | None = None) -> Table:
    try:
        return tomllib.loads(read(path) if text is None else text)
    except tomllib.TOMLDecodeError as error:
        raise DepbookError(f"{path}: {error}") from error


def dump_toml(facts: Table) -> str:
    """Tables last, one line per key, so each change is one line of a diff."""
    lines = [f"{name} = {toml_value(value)}" for name, value in facts.items() if not isinstance(value, dict)]
    for name, table in facts.items():
        if isinstance(table, dict) and table:
            lines += [f"[{name}]", *(f"{json.dumps(key)} = {toml_value(value)}" for key, value in table.items())]
    return "".join(f"{line}\n" for line in lines)


def toml_value(value: typing.Any) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return f"[{', '.join(map(toml_value, value))}]"
    if isinstance(value, dict):
        return f"{{ {', '.join(f'{key} = {toml_value(each)}' for key, each in value.items())} }}"
    return str(value)  # numbers and dates


def split_entry(path: Path) -> tuple[Table, str]:
    """An entry's header, the TOML between its two +++ lines, and its text."""
    match = re.match(r"\+\+\+\n(.*?)^\+\+\+$\n?", read(path), re.DOTALL | re.MULTILINE)
    if not match:
        raise DepbookError(f"{path}: no +++ header")
    return load_toml(path, match[1]), read(path)[match.end() :]


def header(path: Path) -> Table:
    return split_entry(path)[0]


def write_entry(path: Path, facts: Table, text: str) -> None:
    write(path, f"+++\n{dump_toml(facts)}+++\n{text}")


def today() -> datetime.date:
    return datetime.date.today()


def parse_day(text: str) -> datetime.date:
    try:
        return today() if text == "today" else datetime.date.fromisoformat(text)
    except ValueError as error:
        raise DepbookError(f"Not a date: {text}. Write YYYY-MM-DD or today") from error


def parse_values(assignments: list[str], fields: Table) -> Table:
    """['license=MIT', 'versions=~1.2', 'versions=~2.0'] -> values of the fields' types; repeat a list's name."""
    values: Table = {}
    for assignment in assignments:
        name, equals, text = assignment.partition("=")
        if not equals or name not in fields:
            raise DepbookError(f"Not a setting: {assignment}. Write name=value, with one of: {', '.join(fields)}")
        kind = type(fields[name])
        if kind is list:
            values.setdefault(name, []).extend([text] if text else [])
        elif kind is dict:
            key, colon, value = text.partition(":")
            if not colon:
                raise DepbookError(f"Write {name}=<key>:<value>")
            values.setdefault(name, {})[key] = value
        elif kind is bool:
            if text not in ("true", "false"):
                raise DepbookError(f"{name} takes true or false, not {text}")
            values[name] = text == "true"
        elif kind is int:
            if not text.isdecimal():
                raise DepbookError(f"{name} takes a number, not {text}")
            values[name] = int(text)
        else:
            values[name] = parse_day(text) if kind is datetime.date else text
    return values


# --- Projects, and where facts come from


def nearest_project() -> Path | None:
    """The nearest .depbook folder, here or above. The home folder's is no project."""
    here = Path.cwd()
    for folder in (here, *here.parents):
        if (folder / ".depbook").is_dir() and (folder / ".depbook").resolve() != home().resolve():
            return folder / ".depbook"
    return None


def find_project() -> Path:
    project = nearest_project()
    if not project:
        raise DepbookError("No .depbook folder here or above. Run install <project> first")
    return project


def own_config(project: Path) -> Table:
    path = project / "config.toml"
    own = load_toml(path) if path.exists() else {}
    for name, value in own.items():
        if name not in CONFIG or type(value) is not type(CONFIG[name]):
            raise DepbookError(f"{path}: {name} is unknown or of the wrong type. Known: {', '.join(CONFIG)}")
    return own


def load_config(project: Path | None) -> Table:
    own = own_config(project) if project else {}
    return CONFIG | own | {"osv_ecosystems": CONFIG["osv_ecosystems"] | own.get("osv_ecosystems", {})}


def home() -> Path:
    return Path(os.environ.get("DEPBOOK_HOME") or Path.home() / ".depbook")


def repos_file() -> Path:
    return home() / "repos.toml" if home().is_dir() else home()


def load_repos() -> dict[str, Path]:
    """{name: folder} of the projects this machine watches."""
    path = repos_file()
    repos = load_toml(path).get("repos", {}) if path.exists() else {}
    return {name: Path(folder) for name, folder in repos.items()}


def save_repos(repos: dict[str, Path]) -> None:
    write(repos_file(), dump_toml({"repos": {name: str(folder) for name, folder in repos.items()}}))


def shared_groups() -> list[str]:
    """The groups that keep shared facts in the home folder."""
    return sorted(path.parent.name for path in home().glob("*/book")) if home().is_dir() else []


def group_of(config: Table) -> str:
    if not config["group"]:
        raise DepbookError("Which group is this project in? Say it once: config group=work, or personal")
    return config["group"]


def shared_book(config: Table) -> Path | None:
    """The home folder's facts of the project's group, or None."""
    return home() / config["group"] / "book" if config["group"] in shared_groups() else None


def sources(project: Path | None, config: Table) -> list[tuple[str, Path]]:
    """[(name, book folder)] this project may take facts from: its group's, and those other groups made public."""
    found = [(f"shared {group}", home() / group) for group in shared_groups()]
    found = [
        (name, folder / "book")
        for name, folder in found
        if folder.name == config["group"] or load_config(folder)["public"]
    ]
    for name, folder in load_repos().items():
        theirs = folder / ".depbook"
        if not theirs.is_dir() or (project and theirs.resolve() == project.resolve()):
            continue
        settings = load_config(theirs)
        if settings["public"] or (config["group"] and settings["group"] == config["group"]):
            found.append((name, theirs / "book"))
    # The group's shared facts first
    return sorted(found, key=lambda source: source[1] != shared_book(config))


def find_facts(project: Path | None, config: Table, key: str) -> tuple[str, Path] | tuple[None, None]:
    """Where the package's facts are: (whose, path), the project's own first; (None, None) when nowhere."""
    own = [("this project", project / "book")] if project else []
    for name, folder in own + sources(project, config):
        if entry(folder, key).exists():
            return name, entry(folder, key)
    return None, None


def facts_of(project: Path | None, config: Table, key: str) -> Table:
    path = find_facts(project, config, key)[1]
    return header(path) if path else {}


# --- Versions


def number(version: str) -> tuple[tuple[int, ...], bool] | None:
    """'4.1.137.Final' -> ((4, 1, 137), False); True for a suffix whose order we'd have to guess, such as -rc1.

    None when it isn't a version: a commit, a word, 4.1.x.
    """
    match = re.fullmatch(
        r"v?(\d+(?:\.\d+)*)(?:\.(?:Final|RELEASE|GA)"
        r"|([-+]\w[\w.+-]*|\.(?!x\b)[A-Za-z][\w.+-]*|(?:a|b|rc)\d+))?",
        version.strip(),
    )
    if not match:
        return None
    parts = [int(part) for part in match[1].split(".")]
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts), bool(match[2])


def build_tag(version: str) -> tuple[str, int] | None:
    """'b7824' -> ('b', 7824), a tag that only counts builds. At most 5 digits: b782412 could be a short commit."""
    match = re.fullmatch(r"([A-Za-z]+)(\d{1,5})", version.strip())
    return (match[1], int(match[2])) if match else None


def bounds(spec: str) -> list[tuple[str, str]] | None:
    """A range as [(operator, version)], all of which must hold; None when it can't be read."""
    spec = spec.strip()
    maven = re.fullmatch(r"([\[(])([^,]*),([^,]*)([\])])", spec)
    if maven:
        opening, low, high, closing = maven.groups()
        found = [(">=" if opening == "[" else ">", low)] if low.strip() else []
        return found + ([("<=" if closing == "]" else "<", high)] if high.strip() else [])
    if re.fullmatch(r"[~^]\d+(\.\d+)*", spec):  # npm
        parts = [int(part) for part in spec[1:].split(".")]
        if spec[0] == "~":
            fixed = min(len(parts), 2)
        else:  # ^ fixes everything up to the first number that isn't 0
            fixed = next((i for i, part in enumerate(parts) if part), len(parts) - 1) + 1
        return [(">=", spec[1:]), ("<", ".".join(map(str, (*parts[: fixed - 1], parts[fixed - 1] + 1))))]
    if re.match(r"[<>=!]", spec):  # pip, and GitHub's advisories, some with a space for the comma: >=2.7.0 <=2.9.16
        spec = re.sub(r"(?<=\w)\s+(?=[<>=!])", ",", spec)
        clauses = [re.fullmatch(r"\s*(>=|<=|==|!=|>|<|=)\s*([^\s<>=!~]+)\s*", clause) for clause in spec.split(",")]
        return [(clause[1], clause[2]) for clause in clauses if clause] if all(clauses) else None
    return [("==", spec)] if spec else None


def holds(version: str, operator: str, bound: str) -> bool | None:
    """True, False, or None when we can't tell."""
    ours, theirs = number(version), number(bound)
    tag, other = build_tag(version), build_tag(bound)
    if tag and other and tag[0] == other[0] and not (ours or theirs):  # v8 is a version, not a tag
        ours, theirs = ((tag[1],), False), ((other[1],), False)
    if ours is None or theirs is None:
        return None
    if ours[0] == theirs[0] and (ours[1] or theirs[1]) and version != bound:
        return None  # 1.5.0-rc1 against 1.5.0
    difference = (ours[0] > theirs[0]) - (ours[0] < theirs[0])
    return {
        ">=": difference >= 0,
        "<=": difference <= 0,
        ">": difference > 0,
        "<": difference < 0,
        "!=": difference != 0,
    }.get(operator, difference == 0)


def in_range(version: str, spec: str) -> bool | None:
    """True, False, or None when we can't tell."""
    if version == spec:  # also a commit, a digest or a tag
        return True
    found = bounds(spec)
    if not found:
        return None
    return together([holds(version, operator, bound) for operator, bound in found], all_of=True)


def fixes_in(patched: str) -> list[str]:
    """'>= 1.5.2, 2.0.1' -> ['1.5.2', '2.0.1']"""
    return [fix.strip(" >=") for fix in patched.split(",") if fix.strip(" >=")]


def is_affected(version: str, spec: str, patched: str, elsewhere: str = "") -> bool | None:
    """What an advisory's range and its fixes, "1.5.2, 2.0.1", say together. None when we can't tell.

    elsewhere: the fixes in all lines of the advisory, for a line that names none.
    """
    found = bounds(spec) or []
    fixes = fixes_in(patched)
    reached = {holds(version, ">=", fix) for fix in fixes}
    inside = in_range(version, spec)
    is_read = all(number(bound) or build_tag(bound) for _, bound in found)
    if is_read and any(operator in ("<", "<=", "=", "==") for operator, _ in found):
        # A bare 15.0.0 is an end too: people write it for all of 15
        ends = [(operator, bound) for operator, bound in found if operator in ("<", "<=", "==")]
        passed = [end for end in ends if holds(version, "<" if end[0] == "<" else "<=", end[1]) is False]
        if passed and reached == {False}:  # past its end but below the fix: one of them is wrong
            return None
        if passed and not fixes and not any(is_fixed_after(version, *end, fixes_in(elsewhere)) for end in passed):
            return None
        return inside
    if reached == {True}:  # the range has no end, so the fix is the end
        return False
    return True if not spec.strip() and reached == {False} else inside


def is_fixed_after(version: str, operator: str, end: str, fixes: list[str]) -> bool:
    """Whether a range without a fix really ends there. "<= 1.5" may only be the last version somebody tried."""
    return operator == "<" or any(holds(fix, ">", end) and holds(version, ">=", fix) for fix in fixes)


def together(answers: Iterable[bool | None], all_of: bool) -> bool | None:
    """all() or any() where None is "can't tell"."""
    decisive = not all_of
    if decisive in answers:
        return decisive
    return None if None in answers else all_of


# --- Advisories. Sources lag, contradict each other and go out of date, so each one's answer is kept and shown


def osv_reports(url: str, ecosystem: str, name: str, version: str | None) -> list[Table]:
    """What one OSV database lists for this version, or for the package when there is none."""
    query = {"package": {"ecosystem": ecosystem, "name": name}} | ({"version": version} if version else {})
    reports = []
    for advisory in osv_query(url, query):
        ranges = [
            versions
            for affected in advisory.get("affected", [])
            if affected.get("package", {}).get("name", "").lower() == name.lower()
            for versions in affected.get("ranges", [])
            if versions.get("type") != "GIT"
        ]
        reports.append(osv_report(advisory, ranges))
    return reports


def osv_commit_reports(url: str, repository: str, commit: str) -> list[Table]:
    """What one OSV database lists for a commit. Its fixes are commits too."""
    address = f"https://github.com/{repository}".lower()
    reports = []
    for advisory in osv_query(url, {"commit": commit}):
        ranges = [
            versions
            for affected in advisory.get("affected", [])
            for versions in affected.get("ranges", [])
            if versions.get("type") == "GIT" and versions.get("repo", "").lower().removesuffix(".git") == address
        ]
        reports.append(osv_report(advisory, ranges))
    return reports


def osv_query(url: str, query: Table) -> list[Table]:
    found = []
    while True:
        answer, _ = fetch(f"{url.rstrip('/')}/v1/query", query)
        found += answer.get("vulns", [])
        if not answer.get("next_page_token"):
            break
        query = query | {"page_token": answer["next_page_token"]}
    return [advisory for advisory in found if not advisory.get("withdrawn")]


def osv_report(advisory: Table, ranges: list[Table]) -> Table:
    return report(
        advisory["id"],
        advisory.get("aliases"),
        True,
        {event["fixed"] for versions in ranges for event in versions.get("events", []) if "fixed" in event},
        advisory.get("summary"),
        (advisory.get("database_specific") or {}).get("severity"),
        advisory.get("modified"),
    )


@functools.cache  # several advisories ask about the same version
def commit_of(repository: str, version: str) -> str:
    """The commit itself, or the one its tag points to: 1.9.6 may be tagged v1.9.6."""
    if re.fullmatch(r"[0-9a-f]{40}", version):
        return version
    problem = ""
    for tag in (version, f"v{version}") if version[0].isdigit() else (version,):
        try:
            return fetch(f"{GITHUB_API}repos/{repository}/commits/refs/tags/{urllib.parse.quote(tag)}")[0]["sha"]
        except (OSError, ValueError) as error:
            problem = str(error)
    raise OSError(f"no commit found for {version}: {problem}. Ask with the commit as the version")


def has_fix(repository: str, version: str, patched: str) -> tuple[bool | None, str]:
    """Whether the version's history holds every commit named as the fix, and what to say about it.

    Never False: a fix that isn't there may have been applied as another commit.
    """
    fixes = fixes_in(patched)
    if not fixes or not all(re.fullmatch(r"(?=.*[a-f])[0-9a-f]{7,40}", fix) for fix in fixes):  # 20250622 is a date
        return None, ""
    for fix in fixes:
        try:
            # The second page leaves out the changed files, which can be megabytes
            url = f"{GITHUB_API}repos/{repository}/compare/{fix}...{commit_of(repository, version)}?per_page=1&page=2"
            status = fetch(url)[0].get("status")
        except (OSError, ValueError) as error:
            return None, f"nobody said whether {version} has {fix} ({error})"
        if status not in ("ahead", "identical"):
            return None, f"{fix} is not in the history of {version}"
    return True, f"its fix {', '.join(fixes)} is in the history of {version}"


def feed_reports(repository: str, name: str, version: str) -> tuple[list[Table], set[str]]:
    """What a project's own feed (its GitHub Security tab) says about this version, and which packages it names."""
    reports, named = [], set()
    # A github: package is the repository itself, and its advisories name it in many ways, or not at all
    whole = name.lower() == repository.lower()
    names = {name.lower(), *(["", name.lower().split("/")[-1]] if whole else [])}
    for advisory in feed(repository):
        packages = [(item.get("package") or {}, item) for item in advisory.get("vulnerabilities") or []]
        named |= {package.get("name") for package, _ in packages if package.get("name")}
        ours = [item for package, item in packages if (package.get("name") or "").lower() in names]
        if whole:
            ours = ours or [item for _, item in packages] or [{}]  # {}: no version named, so nobody can tell
            named.add(name)
        if not ours or advisory.get("withdrawn_at"):
            continue
        ranges = [(item.get("vulnerable_version_range") or "", item.get("patched_versions") or "") for item in ours]
        verdicts, evidence, elsewhere = [], [], ",".join(patched for _, patched in ranges)
        for spec, patched in ranges:
            verdict = is_affected(version, spec, patched, elsewhere)
            if verdict is None and whole:  # only then does the version surely name a commit of this repository
                fixed, why = has_fix(repository, version, patched)
                verdict = False if fixed else None
                evidence += [why] if why else []
            verdicts.append(verdict)
        fixes = {item["patched_versions"] for item in ours if item.get("patched_versions")}
        reports.append(
            report(
                advisory["ghsa_id"],
                [advisory.get("cve_id")],
                together(verdicts, all_of=False),
                fixes,
                advisory.get("summary"),
                advisory.get("severity"),
                advisory.get("updated_at"),
            )
            | {"evidence": "; ".join(evidence)}
        )
    return reports, named


def report(
    identifier: str,
    aliases: list[str | None] | None,
    affected: bool | None,
    fixes: set[str],
    summary: str | None,
    severity: str | None,
    changed: str | None,
) -> Table:
    severity = (severity or "severity unknown").lower().replace("moderate", "medium")
    in_order = sorted(fixes, key=lambda fix: (number(fix) or ((),))[0])
    fixed = f"fixed in {', '.join(in_order)}" if fixes else "no fix named"
    return {
        "id": identifier,
        "names": {identifier, *filter(None, aliases or [])},
        "affected": affected,
        "summary": summary,
        "severity": severity,
        "fixes": fixes,
        "details": f"{severity}, {fixed}, changed {(changed or 'at an unknown time')[:10]}",
    }


@functools.cache  # one repository serves many packages
def feed(repository: str) -> list[Table]:
    url = f"{GITHUB_API}repos/{repository}/security-advisories?per_page=100"
    found = []
    while url:
        page, headers = fetch(url)
        found += page
        following = re.search(r'<([^>]+)>; rel="next"', headers.get("Link") or "")
        url = following[1] if following else None
    return found


def fetch(url: str, body: Table | None = None, head: bool = False, text: bool = False) -> tuple[typing.Any, typing.Any]:
    """The JSON answer, or its text, or None for head, and the headers. Only GitHub gets the token: without it, 60 calls an hour."""
    headers = {"Content-Type": "application/json", "Accept": "application/vnd.pypi.simple.v1+json, application/json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and url.startswith(GITHUB_API):
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body else None
    request = urllib.request.Request(url, data, headers, method="HEAD" if head else None)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            answer = None if head else response.read().decode() if text else json.load(response)
            return answer, response.headers
    except http.client.HTTPException as error:  # such as an answer cut short
        raise OSError(f"{type(error).__name__}: {error}") from error


def feeds_of(key: str, facts: Table) -> tuple[list[str], list[str]]:
    """The project's GitHub repositories to query, and the pages only a person can read."""
    links = [facts.get("repository", ""), *facts.get("feeds", [])]
    if key.startswith("github/"):  # an action is its repository
        links.insert(0, f"https://github.com/{key.split('/', 1)[1]}")
    repositories, pages = [], []
    for link in filter(None, links):
        match = re.match(r"https://github\.com/([\w.-]+/[\w.-]+)", link)
        if match:
            repositories.append(match[1].removesuffix(".git"))
        elif link != facts.get("repository"):
            pages.append(link)
    return list(dict.fromkeys(repositories)), pages


def why_unknown(key: str, version: str, config: Table) -> str:
    """Why we can't say that this version exists, or nothing when its registry has it."""
    ecosystem, name = key.split("/", 1)
    quoted = urllib.parse.quote(version, safe="")
    if ecosystem == "npm":
        urls = [f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}/{quoted}"]
    elif ecosystem == "pypi":
        urls = [f"https://pypi.org/pypi/{name}/{quoted}/json"]
    elif ecosystem == "maven":
        urls = [f"{url.rstrip('/')}/{pom_path(name, version)}" for url in config["maven_urls"]]
    else:
        return f"depbook knows no registry of {ecosystem}, so nobody checked that {version} exists"
    problems = []
    for url in urls:
        try:
            fetch(url, head=True)
        except OSError as error:
            problems.append(f"{urllib.parse.urlsplit(url).netloc}: {error}")
            continue
        return ""
    return f"no registry has {version}, or none answered ({'; '.join(problems)}). Check the name and the version"


def report_advisories(
    key: str, version: str, facts: Table, config: Table, decision: Table, exists: bool = False
) -> int:
    """Asks every source and prints what each says. NO when any lists an advisory the decision doesn't accept, else UNSURE when
    a source failed, couldn't be compared, or none could answer. exists: we already know that this version does."""
    ecosystem, name = key.split("/")[0], name_of(key)
    repositories, pages = feeds_of(key, facts)
    answers, notes, failed = {}, [], False  # answers: source -> its reports
    for url in config["osv_urls"] if ecosystem in config["osv_ecosystems"] else []:
        source = urllib.parse.urlsplit(url).netloc
        try:
            answers[source] = osv_reports(url, config["osv_ecosystems"][ecosystem], name, version)
        except (OSError, ValueError) as error:
            failed = True
            notes.append(f"{source}: no answer ({error})")
    if not exists and answers and not any(answers.values()):  # OSV says the same about a misspelled name
        unknown = why_unknown(key, version, config)
        failed = failed or bool(unknown)
        notes += [unknown] if unknown else []
    for url in config["osv_urls"] if ecosystem == "github" else []:
        source = urllib.parse.urlsplit(url).netloc
        try:
            commit = commit_of(name, version)
            reports = osv_commit_reports(url, name, commit)
        except (OSError, ValueError) as error:
            failed = True
            notes.append(f"{source}: no answer ({error})")
            continue
        if reports:
            answers[source] = reports
        else:  # it says the same about a commit it has never seen, so this isn't "clean"
            notes.append(f"{source}: lists nothing for commit {commit[:12]}, and may not know this repository")
    for repository in repositories:
        source = f"github.com/{repository}"
        try:
            reports, named = feed_reports(repository, name, version)
        except (OSError, ValueError) as error:
            failed = True
            notes.append(f"{source}: no answer ({error})")
            continue
        if name in named:
            answers[source] = reports
            notes += [
                f"{source}: {each['id']} NOT affected, {each['evidence']}"
                for each in reports
                if each["affected"] is False and each["evidence"]
            ]
        elif named:
            notes.append(
                f"{source}: its advisories name other packages: {', '.join(sorted(named)[:5])}"
                f"{' ...' if len(named) > 5 else ''}"
            )
        else:  # it may publish them elsewhere, so this isn't "clean"
            notes.append(f"{source}: publishes no advisories there")
    if not repositories:
        notes.append("the project's own feed: unknown, set repository or feeds in its book entry")
    notes += [f"read by hand: {page}" for page in pages]

    groups, harmless = [], set()  # harmless: the names of what is fixed, and no source says that it affects us
    for group in same_advisory(answers):
        if any(each["affected"] is not False for _, each in group):
            groups.append(group)
        elif any(each["fixes"] for _, each in group):  # else its range may only end where somebody last looked
            harmless |= {name for _, each in group for name in each["names"]}
    acceptances = decision.get("accepted", {})
    if not failed:  # a source that didn't answer might have said "affected"
        notes += [
            f"{name} is accepted, but doesn't affect {version}: accept ... --drop it, unless another version needs it"
            for name in acceptances
            if name in harmless
        ]
    asked = ", ".join(answers) or "nobody could answer"
    print(f"Advisories for {key}@{version}: {len(groups) or 'none'} (asked: {asked})")
    verdicts = {OK if answers and not failed else UNSURE}
    for group in groups:
        identifier = min((each["id"] for _, each in group), key=lambda text: (not text.startswith("GHSA"), text))
        lapses = [
            why_lapsed(terms, version)
            for name, terms in acceptances.items()
            if any(name in each["names"] for _, each in group)
        ]
        is_accepted = "" in lapses
        lines = [f"    {source}: {says(each)}" for source, each in group]
        silent = [source for source in answers if source not in {source for source, _ in group}]
        lines += [f"    {source}: doesn't list it for this version" for source in silent]
        disagree = silent or any(each["affected"] is not True for _, each in group)
        marks = " [accepted]" if is_accepted else "".join(f" [{why}]" for why in lapses)
        marks += " [SOURCES DISAGREE]" if disagree else ""
        print(f"  {identifier}{marks} {next((each['summary'] for _, each in group if each['summary']), '')}")
        print("\n".join(lines))
        if not is_accepted:
            verdicts.add(NO if any(each["affected"] for _, each in group) else UNSURE)
    for note in notes:
        print(f"  {note}")
    return worst(verdicts)


def says(each: Table) -> str:
    verdict = {True: "affected", False: "NOT affected", None: "can't tell from its range and fix"}[each["affected"]]
    return ", ".join(filter(None, (f"{each['id']} {verdict}", each["details"], each.get("evidence"))))


def same_advisory(answers: dict[str, list[Table]]) -> list[list[tuple[str, Table]]]:
    """Groups the reports that share an id or alias: [[(source, report)]]."""
    groups = []
    for source, reports in answers.items():
        for each in reports:
            matching = [group for group in groups if any(each["names"] & other["names"] for _, other in group)]
            groups = [group for group in groups if group not in matching]
            groups.append([*(item for group in matching for item in group), (source, each)])
    return groups


def worst(verdicts: Iterable[int]) -> int:
    return NO if NO in verdicts else max(verdicts)


# --- The release: its age, and signs that somebody else made it


class Release(typing.NamedTuple):
    published: datetime.datetime | None = None  # None when we have no registry to ask or it doesn't say
    license: str = ""
    warnings: dict = {}  # name -> text; accept takes the name
    notes: tuple = ()


def look_up_release(key: str, version: str, config: Table) -> Release:
    ecosystem, name = key.split("/", 1)
    quoted = urllib.parse.quote(version, safe="")
    if ecosystem == "npm":
        return npm_release(fetch(f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}")[0], version)
    if ecosystem == "pypi":
        return pypi_release(
            fetch(f"https://pypi.org/pypi/{name}/{quoted}/json")[0],
            fetch(f"https://pypi.org/simple/{name}/")[0],
            version,
        )
    if ecosystem == "maven":
        return Release(maven_date(pom_path(name, version), config["maven_urls"]))
    if ecosystem == "github":
        repository = "/".join(name.split("/")[:2])
        return Release(moment(fetch(f"{GITHUB_API}repos/{repository}/releases/tags/{quoted}")[0].get("published_at")))
    return Release()


def moment(text: str | None) -> datetime.datetime | None:
    return datetime.datetime.fromisoformat(text) if text else None


def pom_path(name: str, version: str) -> str:
    group, artifact = name.split("/")
    quoted = urllib.parse.quote(version, safe="")
    return f"{group.replace('.', '/')}/{artifact}/{quoted}/{artifact}-{quoted}.pom"


def maven_date(path: str, urls: list[str]) -> datetime.datetime | None:
    problem = None
    for url in urls:
        try:
            modified = fetch(f"{url.rstrip('/')}/{path}", head=True)[1].get("Last-Modified")
        except OSError as error:
            problem = error
            continue
        return email.utils.parsedate_to_datetime(modified) if modified else None
    if problem:
        raise problem
    return None


def npm_release(package: Table, version: str) -> Release:
    times, versions = package.get("time", {}), package.get("versions", {})
    published = times.get(version)
    ours = versions.get(version, {})
    earlier = [each for each in versions if published and times.get(each, published) < published]
    previous = newest_below(version, earlier)
    before = versions.get(previous, {})
    warnings, notes = {}, []
    if ours.get("deprecated"):
        warnings["deprecated"] = str(ours["deprecated"])
    script, old = npm_install_script(ours), npm_install_script(before)
    if script and previous and script != old:
        warnings["install-script"] = f"installing now runs: {script}. In {previous}: {old or 'nothing'}"
    elif script:
        notes.append(f"installing runs: {script}{f', the same as {previous}' if previous else ''}")
    publisher = ours.get("_npmUser", {}).get("name")
    publishers = {versions[each].get("_npmUser", {}).get("name") for each in earlier} - {None}
    if publisher and publishers and publisher not in publishers:
        warnings["publisher"] = f"published by {publisher}, who published none of the {len(earlier)} earlier versions"
    if before.get("dist", {}).get("attestations") and not ours.get("dist", {}).get("attestations"):
        warnings["provenance"] = f"no proof of which source and build made it, unlike {previous}"
    stated = ours.get("license")
    return Release(moment(published), stated if isinstance(stated, str) else "", warnings, tuple(notes))


def npm_install_script(package: Table) -> str:
    scripts = package.get("scripts") or {}
    return "; ".join(scripts[name] for name in ("preinstall", "install", "postinstall") if scripts.get(name))


def pypi_release(release: Table, project: Table, version: str) -> Release:
    info, files = release.get("info", {}), {}
    for file in project.get("files", []):
        files.setdefault(version_in_file(file["filename"]), []).append(file)
    published = max((file["upload_time_iso_8601"] for file in release["urls"]), default=None)
    previous = newest_below(version, [each for each in files if each])
    ours, before = files.get(version, []), files.get(previous, [])
    warnings, notes = {}, []
    if info.get("yanked"):
        warnings["yanked"] = f"yanked by its authors: {info.get('yanked_reason') or 'no reason given'}"
    status = project.get("project-status", {})
    if status.get("status", "active") != "active":
        why = status.get("reason") or "no reason given"
        warnings[status["status"]] = f"PyPI says the project is {status['status']}: {why}"
    if ours and not has_wheel(ours):
        text = "only a source archive, so installing runs its build script"
        if has_wheel(before):
            warnings["install-script"] = f"{text}, unlike {previous}"
        else:
            notes.append(text)
    if before and all(file.get("provenance") for file in before) and not all(file.get("provenance") for file in ours):
        warnings["provenance"] = f"no proof of which source and build made it, unlike {previous}"
    return Release(moment(published), info.get("license_expression") or "", warnings, tuple(notes))


def version_in_file(name: str) -> str | None:
    """a-1.2-py3-none-any.whl and a-1.2.tar.gz -> 1.2"""
    if name.endswith(".whl"):
        return name.split("-")[1]
    match = re.fullmatch(r".+-([^-]+)\.(?:tar\.\w+|tgz|zip)", name)
    return match[1] if match else None


def has_wheel(files: list[Table]) -> bool:
    return any(file["filename"].endswith(".whl") for file in files)


def newest_below(version: str, others: Iterable[str]) -> str | None:
    """The highest full release lower than this one: 1.9.5, not 2.3, comes before 1.9.6."""
    ours = number(version)
    known = [(number(each), each) for each in others]
    below = [(theirs[0], each) for theirs, each in known if ours and theirs and not theirs[1] and theirs[0] < ours[0]]
    return max(below)[1] if below else None


def look_up_project(repository: str, facts: Table, release: Release, config: Table) -> dict[str, str]:
    """Warnings on the project itself, from its GitHub repository."""
    answer = fetch(f"{GITHUB_API}repos/{repository}")[0]
    warnings = {}
    if answer.get("archived"):
        warnings["archived"] = f"github.com/{repository} is archived: nobody will fix it"
    actual = answer.get("full_name") or repository
    if actual.lower() != repository.lower():
        warnings["moved"] = f"github.com/{repository} is now {actual}. If that is right, set repository"
    pushed = moment(answer.get("pushed_at"))
    if pushed and (datetime.datetime.now(datetime.UTC) - pushed).days > config["abandoned_days"]:
        warnings["abandoned"] = f"nobody has pushed to github.com/{repository} since {pushed.date()}"
    stated = release.license or (answer.get("license") or {}).get("spdx_id") or ""
    recorded = facts.get("license", "")
    if recorded and stated not in ("", "NOASSERTION") and stated.strip("()").lower() not in recorded.lower():
        warnings["license"] = f"its license is now {stated}, and we have written down {recorded}"
    return warnings


def report_warnings(warnings: dict[str, str], accepted: Iterable[str]) -> int:
    verdicts = {OK}
    for name, text in warnings.items():
        print(f"Warning {name}{' [accepted]' if name in accepted else ''}: {text}")
        if name not in accepted:
            verdicts.add(NO if name in ("yanked", "quarantined") else UNSURE)
    return worst(verdicts)


def report_age(key: str, version: str, decision: Table, config: Table, release: Release, problem: str) -> int:
    """NO while the release is too new, UNSURE when nobody says how old it is."""
    reason = decision.get("early", {}).get(version)
    if reason:
        print(f"Age: allowed early: {reason}")
        return OK
    wait = decision.get("min_age_days", config["min_age_days"])
    if not wait:
        print("Age: no wait is set")
        return OK
    if not release.published:
        problem = problem or "no registry says when it was released"
        print(f"Age: {problem}. Look it up: it must be {wait} days old")
        return UNSURE
    released = release.published
    age = (datetime.datetime.now(datetime.UTC) - released).days
    why = ""
    if age < wait and config["critical_age_days"] < wait:
        fixed = critical_fixes(key, version, config)
        if fixed:
            wait, why = config["critical_age_days"], f", the shorter wait: it fixes critical {', '.join(fixed)}"
    print(f"Age: {age} days, released {released.date()}, must be {wait}{why}")
    if age >= wait:
        return OK
    print(f"Too new: wait until {released.date() + datetime.timedelta(wait)}")
    return NO


def critical_fixes(key: str, version: str, config: Table) -> list[str]:
    """The critical advisories this very version fixes, by the OSV databases alone. Whoever hijacks a project could also
    write its feed, so that one can't shorten the wait."""
    ecosystem = config["osv_ecosystems"].get(key.split("/")[0])
    found = set()
    for url in config["osv_urls"] if ecosystem else []:
        try:
            reports = osv_reports(url, ecosystem, name_of(key), None)
        except (OSError, ValueError):
            continue  # then the full wait stands
        found |= {
            each["id"]
            for each in reports
            if each["severity"] == "critical" and number(version) in [number(fix) for fix in each["fixes"]]
        }
    return sorted(found) if number(version) else []


# --- What the project uses: its own files, and for Gradle what Gradle itself resolves


class Declared(typing.NamedTuple):
    """A dependency one of the project's files names."""

    key: str
    spec: str | None  # as written; None when the file leaves it to something else, such as a BOM
    source: str
    label: str = ""  # an action's version, from the comment after its commit


class Usage:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.declared: list[Declared] = []
        self.notes: list[str] = []  # what nobody could read
        self.locks: list[tuple[str, Path, dict[str, set[str]]]] = []  # (ecosystem, folder, {key: {version}})
        self.own: set[str | None] = set()  # the project's own packages, which nobody needs to approve
        self.gradle_blocked: list[str] = []  # what only Gradle can tell, so nobody can say whether it is approved
        self.gradle_risks: list[str] = []  # what makes running it unsafe
        self.gradle_ran = False
        self.added: set[str | None] = set()  # what Gradle's plugins declare on their own

    def name(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def declare(self, ecosystem: str, name: str, spec: str | None, path: Path, label: str = "") -> None:
        key = self.key(ecosystem, name, path)
        if key:
            self.declared.append(Declared(key, (spec or "").strip() or None, self.name(path), label))

    def lock(self, ecosystem: str, path: Path, releases: Iterable[tuple[str, str | None]]) -> None:
        versions = {}
        for name, version in releases:
            key = self.key(ecosystem, name, path)
            if key and version:
                versions.setdefault(key, set()).add(version)
        self.locks.append((ecosystem, path.parent, versions))

    def key(self, ecosystem: str, name: str, path: Path) -> str | None:
        try:
            return parse_package(f"{ecosystem}:{name}")[0]
        except DepbookError:
            self.notes.append(f"{self.name(path)}: can't read the name {name}")
            return None

    def locked(self, ecosystem: str, folder: Path) -> dict[str, set[str]]:
        """{key: {version}} of the nearest lock files at the folder or above, else of them all."""
        locks = [(where, versions) for name, where, versions in self.locks if name == ecosystem]
        above = [where for where, _ in locks if folder.is_relative_to(where)]
        nearest = max(above, key=lambda where: len(where.parts), default=None)
        merged = {}
        for where, versions in locks:
            if nearest in (None, where):
                for key, each in versions.items():
                    merged.setdefault(key, set()).update(each)
        return merged

    def versions_of(self, each: Declared) -> set[str]:
        """The versions really used, as far as the files and Gradle say; empty when they don't."""
        ecosystem = each.key.split("/")[0]
        if each.spec and (ecosystem in ("github", "generic") or is_address(each.spec)):
            return {each.spec}
        found = self.locked(ecosystem, (self.root / each.source).parent).get(each.key, set())
        # A lock file can hold several, some of them only for other packages. Gradle's may differ from what was asked
        matching = {version for version in found if each.spec and in_range(version, each.spec) is not False}
        if ecosystem != "maven" and matching:
            return matching
        exact = exact_version(ecosystem, each.spec)
        return found or ({exact} if exact else set())


def is_address(spec: str) -> bool:
    """Whether it comes from a URL or a repository and not from the registry."""
    return bool(re.search(r"://|^git@|^[\w.-]+/[\w.-]+|^(github|gitlab|bitbucket|gist):", spec))


def exact_version(ecosystem: str, spec: str | None) -> str | None:
    if not spec:
        return None
    if ecosystem == "pypi":
        spec = spec.lstrip("= ") if spec.startswith("==") and "," not in spec else ""
    if ecosystem == "npm" and spec.count(".") < 2:  # 7.3 is a range there
        return None
    return spec if number(spec) else None


def project_files(root: Path, ignored: Iterable[str]) -> Iterator[Path]:
    """The project's files, without build output, hidden folders but .github, submodules, or audit_ignore's."""
    ignored = {each.replace("\\", "/").strip("/") for each in ignored}

    def is_ours(path: Path) -> bool:
        return path.relative_to(root).as_posix() not in ignored

    for folder, folders, files in os.walk(root):
        here = Path(folder)
        folders[:] = sorted(
            name
            for name in folders
            if (name == ".github" or not name.startswith("."))
            and name not in ("node_modules", "build", "dist", "target", "__pycache__")
            and not (here / name / ".git").exists()
            and not (here / name / "pyvenv.cfg").exists()
            and is_ours(here / name)
        )
        yield from (here / name for name in sorted(files) if is_ours(here / name))


def read_usage(project: Path, config: Table) -> Usage:
    """What the project's files say. Runs nothing."""
    usage = Usage(project.parent)
    for path in project_files(usage.root, config["audit_ignore"]):
        reader = next((run for pattern, run in READERS if re.fullmatch(pattern, usage.name(path))), None)
        if not reader:
            continue
        try:
            reader(path, usage, config)
        except (DepbookError, ValueError, LookupError, TypeError, AttributeError, OSError) as error:
            usage.notes.append(f"{usage.name(path)}: can't read it ({type(error).__name__}: {error})")
    usage.declared = [each for each in dict.fromkeys(usage.declared) if each.key not in usage.own]
    return usage


def read_unsupported(path: Path, usage: Usage, _: Table) -> None:
    if path.name not in ("setup.py", "setup.cfg") or re.search(r"(install|setup|extras)_requires?", read(path)):
        usage.notes.append(
            f"{usage.name(path)}: depbook can't read this kind of file. Check it by hand, then name it in audit_ignore"
        )


# npm


def read_package_json(path: Path, usage: Usage, _: Table) -> None:
    data = json.loads(read(path))
    if data.get("name"):
        usage.own.add(usage.key("npm", data["name"], path))
    for group in ("dependencies", "devDependencies", "optionalDependencies"):
        for name, spec in data.get(group, {}).items():
            if re.match(r"(workspace|file|link|portal):", spec):
                continue
            alias = re.fullmatch(r"npm:(@?[^@]+)(?:@(.*))?", spec)
            if alias:
                name, spec = alias[1], alias[2]
            usage.declare("npm", name, None if spec and spec.startswith("catalog:") else spec, path)


def read_package_lock(path: Path, usage: Usage, _: Table) -> None:
    data = json.loads(read(path))
    if "packages" in data:
        usage.lock(
            "npm",
            path,
            [
                (item.get("name") or where.rpartition("node_modules/")[2], item.get("version"))
                for where, item in data["packages"].items()
                if "node_modules/" in where and not item.get("link")
            ],
        )
        return
    found, waiting = [], [data.get("dependencies", {})]
    while waiting:  # version 1 nests them
        for name, item in waiting.pop().items():
            alias = re.fullmatch(r"npm:(@?[^@]+)@(.+)", item["version"])
            found.append((alias[1], alias[2]) if alias else (name, item["version"]))
            waiting.append(item.get("dependencies", {}))
    usage.lock("npm", path, found)


def read_yarn_lock(path: Path, usage: Usage, _: Table) -> None:
    found = []
    for block in re.split(r"\n\s*\n", read(path)):
        head = re.search(r'^"?(@?[^@\s"#]+)@(?:npm:(@?[^@\s",]+)@)?.*:$', block, re.MULTILINE)
        version = re.search(r'^  version:? "?([^"\n]+)"?$', block, re.MULTILINE)
        resolution = re.search(r'^  resolution: "(@?[^@"]+)@npm:', block, re.MULTILINE)  # yarn 2 and later
        if head and version and not version[1].endswith("-use.local"):
            found.append((resolution[1] if resolution else head[2] or head[1], version[1]))
    usage.lock("npm", path, found)


def read_pnpm_lock(path: Path, usage: Usage, _: Table) -> None:
    """Python has no YAML reader, but pnpm writes one package per line."""
    section = re.search(r"^packages:\n(.*?)(?=^\S|\Z)", read(path), re.MULTILINE | re.DOTALL)
    found = []
    for line in re.findall(r"^  (\S.*):$", section[1] if section else "", re.MULTILINE):
        match = re.match(r"'?/?((?:@[^/@]+/)?[^/@]+)[@/](\d[^(_':]*)", line)
        if match:
            found.append((match[1], match[2]))
        elif "@file:" not in line and "@link:" not in line:
            usage.notes.append(f"{usage.name(path)}: not from the registry: {line}")
    usage.lock("npm", path, found)


# Python


def declare_requirement(text: str, path: Path, usage: Usage) -> None:
    match = re.match(r"([A-Za-z0-9][\w.-]*)\s*(?:\[[^]]*])?\s*(?:@\s*(\S+)|\(?([^;)]*)\)?)", text.strip())
    if not match:
        usage.notes.append(f"{usage.name(path)}: can't read {text.strip()}")
        return
    usage.declare("pypi", match[1], match[2] or match[3], path)


def read_pyproject(path: Path, usage: Usage, _: Table) -> None:
    data = load_toml(path)
    meta, tool = data.get("project", {}), data.get("tool", {})
    poetry = tool.get("poetry", {})
    for name in filter(None, (meta.get("name"), poetry.get("name"))):
        usage.own.add(usage.key("pypi", name, path))
    for name, source in tool.get("uv", {}).get("sources", {}).items():
        if isinstance(source, dict) and (source.get("workspace") or "path" in source):
            usage.own.add(usage.key("pypi", name, path))
        elif isinstance(source, dict) and source.keys() & {"git", "url"}:
            usage.declare("pypi", name, source.get("git") or source["url"], path)
    groups = [
        meta.get("dependencies", []),
        data.get("build-system", {}).get("requires", []),
        *meta.get("optional-dependencies", {}).values(),
        *data.get("dependency-groups", {}).values(),
    ]
    for text in (text for group in groups for text in group if isinstance(text, str)):  # a table includes a group
        declare_requirement(text, path, usage)
    tables = [
        poetry.get("dependencies", {}),
        poetry.get("dev-dependencies", {}),
        *(group.get("dependencies", {}) for group in poetry.get("group", {}).values()),
    ]
    for name, value in (item for table in tables for item in table.items()):
        for each in value if isinstance(value, list) else [value]:
            facts = each if isinstance(each, dict) else {"version": each}
            if name.lower() != "python" and "path" not in facts:
                spec = facts.get("git") or facts.get("url") or facts.get("version")
                usage.declare("pypi", name, None if spec == "*" else spec, path)


def read_requirements(path: Path, usage: Usage, config: Table, seen: tuple[Path, ...] = ()) -> None:
    text = re.sub(r"\\\n", " ", read(path))
    lines = [re.sub(r"(^|\s)#.*", "", line).strip() for line in text.splitlines()]
    pinned, hashed = [], []
    is_compiled = path.suffix == ".txt" and path.with_suffix(".in").exists()  # pip-compile's: a lock file
    for line in filter(None, lines):
        included = re.match(r"(?:-r|-c|--requirement|--constraint)[\s=]*(\S+)", line)
        if included:
            other = (path.parent / included[1]).resolve()
            if not other.is_relative_to(usage.root) or not other.is_file():
                usage.notes.append(f"{usage.name(path)}: can't read {included[1]}")
            elif not re.fullmatch(REQUIREMENTS, usage.name(other)) and other not in seen:  # else it is read anyway
                read_requirements(other, usage, config, (*seen, other))
            continue
        editable = re.match(r"(?:-e|--editable)[\s=]*(\S+)", line)
        if editable or re.match(r"\.{0,2}/|\.$|[\w+]+://", line):
            address = editable[1] if editable else line
            if "://" in address:
                usage.notes.append(f"{usage.name(path)}: not from the registry: {address}")
            continue
        if line.startswith("-"):
            continue
        requirement = re.split(r"\s--", line)[0]
        exact = re.match(r"([\w.-]+)\s*(?:\[[^]]*])?\s*==\s*([^\s;,*]+)\s*(?:;|$)", requirement)
        pinned.append(exact and (exact[1], exact[2]))
        hashed.append("--hash" in line)
        if not is_compiled:
            declare_requirement(requirement, path, usage)
    # With hashes pip refuses whatever the file doesn't list, so the list is complete
    if pinned and all(pinned) and (is_compiled or all(hashed)):
        usage.lock("pypi", path, pinned)


def read_python_lock(path: Path, usage: Usage, _: Table) -> None:
    data = load_toml(path)
    found = []
    for item in data.get("package", []) + data.get("packages", []):  # packages in pylock.toml
        source = item.get("source", {})
        is_local = source.keys() & {"editable", "virtual", "directory", "path"} or source.get("type") == "directory"
        if not is_local and "directory" not in item and "path" not in item:
            found.append((item["name"], item.get("version")))
    usage.lock("pypi", path, found)


# GitHub Actions


def read_workflow(path: Path, usage: Usage, _: Table) -> None:
    uses = r"""^\s*(?:-\s*)?["']?uses["']?\s*:\s*["']?([^\s"'#]+)["']?[ \t]*(?:#[ \t]*(\S+))?"""
    for target, label in re.findall(uses, read(path), re.MULTILINE):
        if target.startswith("./"):
            continue
        name, at, ref = target.partition("@")
        if "://" in target or not at or "/" not in name:
            usage.notes.append(f"{usage.name(path)}: can't read uses: {target}")
            continue
        usage.declare("github", "/".join(name.split("/")[:2]), ref, path, label)


# Gradle. The files are read first: running Gradle runs its plugins, so they must be approved by then

GRADLE_PLUGINS = {
    "org.jetbrains.kotlin.jvm": "org.jetbrains.kotlin:kotlin-gradle-plugin",
    "org.jetbrains.kotlin.android": "org.jetbrains.kotlin:kotlin-gradle-plugin",
    "org.jetbrains.kotlin.multiplatform": "org.jetbrains.kotlin:kotlin-gradle-plugin",
    "org.jetbrains.kotlin.plugin.serialization": "org.jetbrains.kotlin:kotlin-serialization",
    "org.jetbrains.kotlin.plugin.spring": "org.jetbrains.kotlin:kotlin-allopen",
    "org.jetbrains.kotlin.plugin.jpa": "org.jetbrains.kotlin:kotlin-noarg",
}


def plugin_module(identifier: str, config: Table) -> str:
    known = GRADLE_PLUGINS | config["gradle_plugins"]
    return known.get(identifier, f"{identifier}:{identifier}.gradle.plugin")


def read_gradle(path: Path, usage: Usage, config: Table) -> None:
    text = re.sub(
        r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|//[^\n]*|/\*.*?\*/""",  # comments, not the // in a URL
        lambda match: match[1] or " ",
        read(path),
        flags=re.DOTALL,
    )
    known = gradle_constants(path, usage.root, text)

    def declare(name: str, spec: str | None) -> None:
        name, spec = (
            re.sub(r"\$\{?(\w+)}?", lambda match: known.get(match[1], match[0]), each or "") for each in (name, spec)
        )
        if "$" in name + spec:
            usage.gradle_blocked.append(f"{usage.name(path)}: can't read {name}{':' if spec else ''}{spec}")
        else:
            usage.declare("maven", name, spec, path)

    quoted = r"""["']([^"'\n]+)["']"""
    version_part = rf"""\s*\.?\s*version\s*\(?\s*(?:{quoted}|(\w+))"""
    for identifier, version, variable in re.findall(rf"\bid\s*\(?\s*{quoted}\s*\)?{version_part}", text):
        declare(plugin_module(identifier, config), version or f"${variable}")
    for name, version, variable in re.findall(rf"\bkotlin\s*\(\s*{quoted}\s*\){version_part}", text):
        declare(plugin_module(f"org.jetbrains.kotlin.{name}", config), version or f"${variable}")
    for address in re.findall(r"""\bapply\s*\(?\s*from\s*[:=]\s*["'](https?:[^"']+)""", text):
        usage.gradle_risks.append(f"{usage.name(path)}: runs a script from {address}")

    part = r"[\w.${}-]+"
    blocks = list(gradle_blocks(text, "dependencies"))
    for block in blocks:
        for name, version in re.findall(rf"""["']({part}:{part})(?::([^"':@\n]+))?(?:[:@][^"'\n]*)?["']""", block):
            declare(name, version)
        in_parts = rf"\bgroup\s*[:=]\s*{quoted}\s*,\s*name\s*[:=]\s*{quoted}(?:\s*,\s*version\s*[:=]\s*{quoted})?"
        for group, name, version in re.findall(in_parts, block):
            declare(f"{group}:{name}", version)
        for name, version in re.findall(rf"(?<![\w.])kotlin\s*\(\s*{quoted}\s*(?:,\s*{quoted}\s*)?\)", block):
            declare(f"org.jetbrains.kotlin:kotlin-{name}", version)
    # Elsewhere, such as force(...), only what has a version: "app:sub:task" is a task
    rest = functools.reduce(lambda left, block: left.replace(block, ""), blocks, text)
    for name, version in re.findall(rf"""["']({part}:{part}):(\d[^"':@\n]*|\$[^"':@\n]+)["']""", rest):
        declare(name, version)


def gradle_constants(path: Path, root: Path, text: str) -> dict[str, str]:
    """Names a version may be written as: gradle.properties, and plain strings in the file itself."""
    known = {}
    folders = [folder for folder in path.parents if folder.is_relative_to(root)]
    for folder in reversed(folders):
        if (folder / "gradle.properties").is_file():
            known |= re.findall(r"^\s*([\w.]+)\s*[=:]\s*(\S+)\s*$", read(folder / "gradle.properties"), re.MULTILINE)
    return known | dict(re.findall(r"""\b(\w+)\s*=\s*["']([^"'$\n]+)["']""", text))


def gradle_blocks(text: str, name: str) -> Iterator[str]:
    for start in re.finditer(rf"\b{name}\s*\{{", text):
        depth, end = 1, start.end()
        while depth and end < len(text):
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            end += 1
        yield text[start.end() : end]


def read_version_catalog(path: Path, usage: Usage, config: Table) -> None:
    data = load_toml(path)

    def version_of(value: typing.Any) -> str | None:
        if isinstance(value, dict) and "ref" in value:
            value = data["versions"][value["ref"]]
        if isinstance(value, dict):
            value = value.get("strictly") or value.get("require") or value.get("prefer")
        return value

    for item in data.get("libraries", {}).values():
        if isinstance(item, str):
            group, name, version = (item.split(":") + [None])[:3]
            usage.declare("maven", f"{group}:{name}", version, path)
        else:
            usage.declare(
                "maven", item.get("module") or f"{item['group']}:{item['name']}", version_of(item.get("version")), path
            )
    for item in data.get("plugins", {}).values():
        if isinstance(item, str):
            identifier, _, version = item.partition(":")
        else:
            identifier, version = item["id"], version_of(item.get("version"))
        if version:  # else it is Gradle's own, or comes from the build itself
            usage.declare("maven", plugin_module(identifier, config), version, path)


def read_gradle_lock(path: Path, usage: Usage, _: Table) -> None:
    usage.lock("maven", path, re.findall(r"^([^#:=\s]+:[^:=\s]+):([^=\s]+)=", read(path), re.MULTILINE))


def read_gradle_wrapper(path: Path, usage: Usage, _: Table) -> None:
    line = re.search(r"^\s*distributionUrl\s*=\s*(\S+)", read(path), re.MULTILINE)
    if not line:
        raise DepbookError("no distributionUrl")
    address = line[1].replace("\\", "")
    official = re.fullmatch(r"https://services\.gradle\.org/distributions/gradle-(.+)-(?:bin|all)\.zip", address)
    usage.declare("generic", "gradle", official[1] if official else address, path)
    if not re.search(r"^\s*distributionSha256Sum\s*=\s*[0-9a-f]{64}\s*$", read(path), re.MULTILINE):
        usage.gradle_risks.append(
            f"{usage.name(path)}: no distributionSha256Sum, so nobody checks the Gradle it downloads"
        )


REQUIREMENTS = r"(.*/)?([\w.-]*requirements[\w.-]*|requirements/[\w.-]+)\.(txt|in)"
READERS = [
    (r"(.*/)?package\.json", read_package_json),
    (r"(.*/)?(package-lock|npm-shrinkwrap)\.json", read_package_lock),
    (r"(.*/)?yarn\.lock", read_yarn_lock),
    (r"(.*/)?pnpm-lock\.yaml", read_pnpm_lock),
    (r"(.*/)?pyproject\.toml", read_pyproject),
    (REQUIREMENTS, read_requirements),
    (r"(.*/)?((uv|poetry|pdm)\.lock|pylock(\.[\w-]+)?\.toml)", read_python_lock),
    (r"\.github/workflows/[^/]+\.ya?ml|(.*/)?action\.ya?ml", read_workflow),
    (r"(.*/)?[^/]+\.gradle(\.kts)?", read_gradle),
    (r"(.*/)?[^/]+\.versions\.toml", read_version_catalog),
    (r"(.*/)?[\w-]*gradle\.lockfile", read_gradle_lock),
    (r"(.*/)?gradle/wrapper/gradle-wrapper\.properties", read_gradle_wrapper),
    (r"(.*/)?(Pipfile|setup\.py|setup\.cfg|pom\.xml|bun\.lockb?)", read_unsupported),
]
GRADLE_FILE = r"\.gradle(\.kts)?$|\.versions\.toml$"

# Added to the build from outside, so nothing in the project changes. It asks for metadata only, not jars.
# Writes to a file: the daemon may outlive us and keep our pipes open
GRADLE_SCRIPT = """
def out = new File('%s')
def say = { Object... parts -> out.append(parts.join('\\t') + '\\n', 'UTF-8') }
def list = { kind, configurations ->
    configurations.findAll { it.canBeResolved }.each { configuration ->
        def result = configuration.incoming.resolutionResult
        result.allComponents.each {
            if (it.id instanceof org.gradle.api.artifacts.component.ModuleComponentIdentifier)
                say(kind, it.id.group + ':' + it.id.module, it.id.version)
        }
        result.allDependencies.each {
            if (it instanceof org.gradle.api.artifacts.result.UnresolvedDependencyResult)
                say('unresolved', it.attempted, configuration.name)
        }
        if (kind == 'library') result.root.dependencies.each {
            if (it.requested instanceof org.gradle.api.artifacts.component.ModuleComponentSelector)
                say('direct', it.requested.group + ':' + it.requested.module, '')
        }
    }
}
gradle.settingsEvaluated { list('plugin', it.buildscript.configurations) }
gradle.projectsEvaluated { build ->
    say('build', build.rootProject.projectDir.canonicalPath, '')
    build.rootProject.allprojects { project ->  // not each: only this locks the project, as resolving needs
        list('plugin', project.buildscript.configurations)
        list('library', project.configurations)
    }
}
"""


# What a build needs from the environment. The rest stays here: in CI it holds tokens, and the build's code could send them
GRADLE_ENV = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "TMPDIR",
    "HOME",
    "HOMEDRIVE",
    "HOMEPATH",
    "USERPROFILE",
    "USER",
    "USERNAME",
    "LOGNAME",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "LANG",
    "LC_ALL",
    "JAVA_HOME",
    "GRADLE_USER_HOME",
    "ANDROID_HOME",
    "ANDROID_SDK_ROOT",
    "CI",
)


def gradle_environment(extra: Iterable[str]) -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if name.upper() in (*GRADLE_ENV, *map(str.upper, extra))}


def wrapper_risk(folder: Path, version: str) -> str | None:
    """gradle-wrapper.jar runs before anything else, and no reviewer can read it. Is it the one Gradle published?"""
    jar = folder / "gradle/wrapper/gradle-wrapper.jar"
    if not jar.is_file():
        return f"{jar} is missing"
    try:
        expected = fetch(f"https://services.gradle.org/distributions/gradle-{version}-wrapper.jar.sha256", text=True)[0]
    except (OSError, ValueError) as error:
        return f"nobody could check gradle-wrapper.jar: no answer from services.gradle.org ({error})"
    if hashlib.sha256(jar.read_bytes()).hexdigest() == expected.strip():
        return None
    return (
        f"{jar} is not the one of Gradle {version}. An older one is harmless, a changed one is not: "
        f"get it anew with gradlew wrapper --gradle-version {version}, and look at the diff"
    )


def run_gradle(folder: Path, offline: bool, extra: Iterable[str] = ()) -> list[tuple[str, ...]]:
    """[(kind, name, version)] from Gradle itself, by the build's own wrapper."""
    is_windows = os.name == "nt"
    wrapper = folder / ("gradlew.bat" if is_windows else "gradlew")
    if not wrapper.is_file():
        raise DepbookError(f"{wrapper} is missing")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        script, out, log = (Path(temporary).resolve() / name for name in ("depbook.gradle", "out", "log"))
        out.touch()
        write(script, GRADLE_SCRIPT % out.as_posix().replace("'", "\\'"))
        # No daemon: nothing of the build stays behind. Strict: a checksum the project keeps can't be waved through
        command = [
            *([] if is_windows else ["sh"]),
            str(wrapper),
            "--quiet",
            "--no-daemon",
            "--no-configuration-cache",
            "--dependency-verification",
            "strict",
            "--no-configure-on-demand",
            "-Dorg.gradle.unsafe.isolated-projects=false",
            "--init-script",
            str(script),
            *(["--offline"] if offline else []),
            "help",
        ]
        with log.open("wb") as output:
            code = subprocess.run(
                command,
                cwd=folder,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                env=gradle_environment(extra),
            ).returncode
        if code:
            text = log.read_text(encoding="utf-8", errors="replace").strip()
            raise DepbookError(f"Gradle failed in {folder}:\n{text[-2000:]}")
        return sorted({tuple(line.split("\t")) for line in read(out).splitlines()})


def gradle_folders(usage: Usage) -> list[Path]:
    return [(usage.root / each.source).parents[2] for each in usage.declared if each.key == "generic/gradle"]


def resolve_gradle(usage: Usage, offline: bool, extra: Iterable[str]) -> None:
    """Adds what Gradle resolves: versions from BOMs, those a conflict raised, and all that comes with them."""
    usage.locks = [lock for lock in usage.locks if lock[0] != "maven"]  # Gradle has read those itself
    seen = set()
    for folder in gradle_folders(usage):
        if folder.resolve() in seen:  # part of a build that already ran
            continue
        try:
            found = run_gradle(folder, offline, extra)
        except (DepbookError, OSError) as error:
            usage.notes.append(str(error))
            continue
        usage.gradle_ran = True
        seen |= {Path(name).resolve() for kind, name, _ in found if kind == "build"}
        usage.lock(
            "maven",
            folder / "gradlew",
            [(name, version) for kind, name, version in found if kind in ("plugin", "library")],
        )
        usage.added |= {usage.key("maven", name, folder / "gradlew") for kind, name, _ in found if kind == "direct"}
        usage.notes += [
            f"Gradle couldn't resolve {name} ({configuration})"
            for kind, name, configuration in found
            if kind == "unresolved"
        ]
    for source in sorted({each.source for each in usage.declared if re.search(GRADLE_FILE, each.source)}):
        if not any((usage.root / source).resolve().is_relative_to(folder) for folder in seen):
            usage.notes.append(f"{source}: no Gradle run covered it")


# --- Commands on what the project uses


def judge(each: Declared, usage: Usage, decisions: dict[str, Table]) -> list[tuple[int | None, str, str]]:
    """[(verdict, version, why)] on one declared dependency; a None verdict waits for Gradle."""
    decision = decisions.get(each.key, {})
    versions = usage.versions_of(each)
    if versions or decision.get("status") != "approved":
        named = sorted(versions) or [each.spec or "any version"]
        return [(verdict, version, why) for version in named for verdict, why in [approval(decision, version)]]
    if each.spec and each.spec in decision.get("versions", []):
        return [(OK, each.spec, "")]
    if each.key.startswith("maven/") and not each.spec and not usage.gradle_ran:
        return [(None, "any version", "Gradle has to say its version")]
    return [(UNSURE, each.spec or "any version", "Can't tell: no lock file says which version it is")]


def look_at_use(project: Path, config: Table, options: argparse.Namespace) -> tuple[Usage, dict[str, Table]]:
    """What the project uses, with Gradle's own answer unless the files name something that isn't approved."""
    usage = read_usage(project, config)
    decisions = {key: header(entry(project / "decisions", key)) for key in keys(project / "decisions")}
    has_wrapper = any(each.key == "generic/gradle" for each in usage.declared)
    if not has_wrapper and any(re.search(GRADLE_FILE, each.source) for each in usage.declared):
        usage.notes.append("no Gradle wrapper, so nobody could ask Gradle for the versions")
    if options.no_gradle or not has_wrapper:
        return usage, decisions
    if not options.offline:
        versions = {each.source: each.spec or "" for each in usage.declared if each.key == "generic/gradle"}
        risks = [
            wrapper_risk((usage.root / source).parents[2], version)
            for source, version in versions.items()
            if not is_address(version)
        ]
        usage.gradle_risks += filter(None, risks)
    blocked = (
        usage.gradle_risks
        + usage.gradle_blocked
        + [
            f"{each.key}@{version}"
            for each in usage.declared
            if each.key.startswith(("maven/", "generic/gradle"))
            for verdict, version, _ in judge(each, usage, decisions)
            if verdict
        ]
    )
    if blocked and not options.run_gradle:
        usage.notes.append(
            "Gradle was not run, since that runs its plugins. First settle: "
            f"{', '.join(dict.fromkeys(blocked))}. To run it anyway: --run-gradle"
        )
        return usage, decisions
    print("Asking Gradle for the versions it resolves", file=sys.stderr)
    resolve_gradle(usage, options.offline, config["gradle_env"])
    return usage, decisions


def unread(usage: Usage) -> dict[str, None]:
    return dict.fromkeys(usage.notes + usage.gradle_risks + ([] if usage.gradle_ran else usage.gradle_blocked))


def audit(options: argparse.Namespace) -> int:
    """Compares what the project uses with what it decided. Asks no advisory source."""
    project = find_project()
    config = load_config(project)
    usage, decisions = look_at_use(project, config, options)
    findings, waiting = {}, set()  # {(verdict, text): files}
    for each in usage.declared:
        for verdict, version, why in judge(each, usage, decisions):
            if verdict is None:
                waiting.add(each.key)
            elif verdict:
                findings.setdefault((verdict, f"{each.key}@{version}: {why}"), []).append(each.source)
        is_commit = re.fullmatch(r"[0-9a-f]{40,64}", each.spec or "")
        if each.key.startswith("github/") and config["pin_actions"] and not is_commit:
            text = f"{each.key}@{each.spec}: Not pinned: a tag or a branch can be moved, a commit can't"
            findings.setdefault((NO, text), []).append(each.source)
    declared = {each.key for each in usage.declared}
    used = declared.union(*(versions for _, _, versions in usage.locks))
    for key in used - declared:
        if decisions.get(key, {}).get("status") == "rejected":
            findings[NO, f"{key}: Rejected here, but another package brings it in"] = []
    findings |= {(UNSURE, note): [] for note in unread(usage)}
    for (verdict, text), files in sorted(findings.items()):
        where = f" ({', '.join(dict.fromkeys(files))})" if files else ""
        print(f"{'NO' if verdict == NO else 'UNSURE':<7}{text}{where}")
    print(f"{len(declared)} declared, {len(used - declared)} more come with them")
    if waiting:
        print(f"Only Gradle knows the versions of: {', '.join(sorted(waiting))}")
    added = {key for key in usage.added if key} - declared - decisions.keys()
    if added:
        print(f"Gradle's plugins add, without a decision here: {', '.join(sorted(added))}")
    complete = {ecosystem for ecosystem, _, _ in usage.locks if ecosystem != "maven" or usage.gradle_ran}
    unused = [
        key
        for key, decision in decisions.items()
        if key.split("/")[0] in complete
        and key not in used
        and decision.get("status") == "approved"
        and decision.get("scope") == "build"
    ]
    if unused:
        print(f"Approved, but nothing here uses it: {', '.join(unused)}")
    return worst({OK, *(verdict for verdict, _ in findings)})


def advisories_in_use(project: Path, config: Table, options: argparse.Namespace) -> int:
    """Every version in the lock files and from Gradle, with all that comes along."""
    usage, decisions = look_at_use(project, config, options)
    releases = {(key, version) for _, _, versions in usage.locks for key, each in versions.items() for version in each}
    for each in usage.declared:
        versions = {each.label} if number(each.label) else usage.versions_of(each)
        releases |= {(each.key, version) for version in versions}
        if not versions:
            usage.notes.append(f"{each.key}: nothing says which version is used ({each.source})")
    for ecosystem in sorted({each.key.split("/")[0] for each in usage.declared} & {"npm", "pypi", "maven"}):
        if not any(name == ecosystem for name, _, _ in usage.locks):
            usage.notes.append(f"{ecosystem}: no lock file, so what its packages bring along wasn't checked")
    known = [release for release in sorted(releases) if release[0].split("/")[0] in config["osv_ecosystems"]]
    listed = set()
    for url in config["osv_urls"] if known else []:
        try:
            listed |= osv_listed(url, known, config)
        except (OSError, ValueError) as error:
            usage.notes.append(f"{urllib.parse.urlsplit(url).netloc}: no answer ({error})")
    verdicts, quiet = {OK}, 0
    for key, version in sorted(releases):
        facts = facts_of(project, config, key)
        if (key, version) in known and (key, version) not in listed and not feeds_of(key, facts)[0]:
            quiet += 1
            continue
        decision = decisions.get(key, {})
        verdicts.add(report_advisories(key, version, facts, config, decision, exists=True))  # somebody installed it
    print(f"{len(releases)} versions in use. For {quiet} of them OSV had nothing, and no other source is known")
    for note in unread(usage):
        verdicts.add(UNSURE)
        print(f"UNSURE {note}")
    return worst(verdicts)


def osv_listed(url: str, releases: list[Keyed], config: Table) -> set[Keyed]:
    """Those of the releases that one OSV database has any advisory for. One call asks about a thousand."""
    listed = set()
    for start in range(0, len(releases), 1000):
        part = releases[start : start + 1000]
        queries = [
            {
                "package": {"ecosystem": config["osv_ecosystems"][key.split("/")[0]], "name": name_of(key)},
                "version": version,
            }
            for key, version in part
        ]
        results = fetch(f"{url.rstrip('/')}/v1/querybatch", {"queries": queries})[0].get("results", [])
        if len(results) != len(part):
            raise ValueError(f"{len(results)} answers to {len(part)} questions")
        listed |= {release for release, answer in zip(part, results, strict=True) if answer}
    return listed


# --- Commands that read


def show(options: argparse.Namespace) -> int:
    key, _ = parse_package(options.package)
    project = find_project()
    decision = entry(project / "decisions", key)
    if decision.exists():
        print(f"## This project's decision\n\n{read(decision)}")
    else:
        print("## This project has no decision: not approved here\n")
    whose, facts = find_facts(project, load_config(project), key)
    if facts:
        print(f"## Facts, from {whose}\n\n{read(facts)}")
        return OK
    print("## Nobody has facts on it")
    return OK if decision.exists() else NO


def list_entries(options: argparse.Namespace) -> int:
    project = find_project()
    decided, known = keys(project / "decisions"), keys(project / "book")
    for key in sorted({*decided, *known}):
        line = f"{key}: no decision"
        if key in decided:
            facts = header(entry(project / "decisions", key))
            versions = " or ".join(facts.get("versions", []))
            line = f"{key}: {facts.get('status', '?')} {versions} ({facts.get('scope', '?')}, {facts.get('date', '?')})"
        if key not in known:
            line += ", no facts"
        if options.text.lower() in line.lower():
            print(line)
    return OK


def check(options: argparse.Namespace) -> int:
    key, version = parse_release(options.package)
    project = find_project()
    config = load_config(project)
    path = entry(project / "decisions", key)
    decision = header(path) if path.exists() else {}
    approved, why = approval(decision, version)
    print(why)
    facts, accepted = facts_of(project, config, key), accepted_here(decision, version)
    verdicts, release, problem = {approved}, Release(), ""
    try:
        release = look_up_release(key, version, config)
    except (OSError, ValueError, LookupError) as error:
        problem = f"no answer ({error})"
    verdicts.add(report_age(key, version, decision, config, release, problem))
    if problem and key.startswith(("npm/", "pypi/")):
        print(f"Release: {problem}, so nobody looked for signs of a hijack")
        verdicts.add(UNSURE)
    for note in release.notes:
        print(f"Release: {note}")
    verdicts.add(report_warnings(release.warnings, accepted))
    for repository in feeds_of(key, {"repository": facts.get("repository", "")})[0][:1]:
        try:
            verdicts.add(report_warnings(look_up_project(repository, facts, release, config), accepted))
        except (OSError, ValueError) as error:
            print(f"Project: no answer from github.com/{repository} ({error})")
            verdicts.add(UNSURE)
    verdicts.add(report_advisories(key, version, facts, config, decision, exists=bool(release.published)))
    return worst(verdicts)


def accepted_here(decision: Table, version: str) -> set[str]:
    return {name for name, terms in decision.get("accepted", {}).items() if not why_lapsed(terms, version)}


def why_lapsed(terms: Table, version: str) -> str:
    """Why an acceptance doesn't hold for this version today, or nothing when it does."""
    if expired(terms):
        return f"accepted until {terms['until']}"
    if "versions" not in terms or together([in_range(version, spec) for spec in terms["versions"]], all_of=False):
        return ""
    return f"accepted only for {' or '.join(terms['versions'])}"


def expired(terms: Table) -> bool:
    """An accepted advisory counts again from its until day on."""
    return "until" in terms and terms["until"] <= today()


def approval(decision: Table, version: str) -> tuple[int, str]:
    """(verdict, why)"""
    if not decision:
        return NO, "Not approved: this project has no decision"
    versions = decision.get("versions", [])
    if decision.get("status") != "approved":
        return NO, f"Not approved: the decision is '{decision.get('status')}'"
    answer = together([in_range(version, spec) for spec in versions], all_of=False)
    if answer and (number(version) or ((), False))[1] and version not in versions:
        answer = None  # a range doesn't approve its pre-releases
    if answer:
        return OK, f"Approved: {' or '.join(versions)}, {decision.get('date')}"
    if answer is None:
        return UNSURE, f"Can't tell: compare {version} with {' or '.join(versions)} by hand"
    return NO, f"Not approved: {version} is outside {' or '.join(versions) or 'every range: none is given'}"


def advisories(options: argparse.Namespace) -> int:
    project = nearest_project() if options.packages and not options.used else find_project()
    config = load_config(project)
    if options.used:
        if options.packages:
            raise DepbookError("--used asks about everything the project uses: leave the packages out")
        return advisories_in_use(find_project(), config, options)
    if options.packages:
        wanted = [parse_package(package) for package in options.packages]
    else:
        book = find_project() / "book"
        wanted = [(key, header(entry(book, key)).get("reviewed")) for key in keys(book)]
    verdicts = {OK}
    for key, version in wanted:
        if not version:
            print(f"Advisories for {key}: no version to ask about")
            verdicts.add(UNSURE)
            continue
        path = entry(project / "decisions", key) if project else None
        decision = header(path) if path and path.exists() else {}
        verdicts.add(report_advisories(key, version, facts_of(project, config, key), config, decision))
    return worst(verdicts)


def stale(options: argparse.Namespace) -> int:
    """What needs another look today, by its dates. Offline: advisories finds the new ones."""
    project = find_project()
    config = load_config(project)
    findings = []
    for key in keys(project / "book"):
        checked = header(entry(project / "book", key)).get("checked")
        if not checked:
            findings.append(f"{key}: nobody has checked its facts")
        elif (today() - checked).days > config["stale_days"]:
            findings.append(f"{key}: facts checked {(today() - checked).days} days ago")
    for key in keys(project / "decisions"):
        decision = header(entry(project / "decisions", key))
        findings += [
            f"{key}: reminder of {day}: {text}"
            for day, text in sorted(decision.get("remind", {}).items())
            if parse_day(day) <= today()
        ]
        findings += [
            f"{key}: {name} was accepted until {terms['until']}: {terms['reason']}"
            for name, terms in decision.get("accepted", {}).items()
            if expired(terms)
        ]
        if decision.get("status") == "proposed" and (today() - decision["date"]).days > config["proposed_days"]:
            findings.append(f"{key}: proposed {decision['date']}, still waiting for a yes or a no")
    print("\n".join(findings) or "Nothing is stale")
    return NO if findings else OK


SECRETS = (
    r"\b(AKIA|ASIA)[0-9A-Z]{16}\b|\bgh[pousr]_\w{30,}|\bgithub_pat_\w{20,}|\bglpat-[\w-]{20,}|\bnpm_\w{30,}"
    r"|\bpypi-[\w-]{50,}|\bxox[abeprs]-[\w-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY|://[^/\s:@]+:[^/\s:@]+@"
)


def lint(options: argparse.Namespace) -> int:
    """Whether the files themselves are in order. Offline."""
    project = find_project()
    config = load_config(project)
    findings = []
    for folder, fields in ((project / "book", FACT_FIELDS), (project / "decisions", DECISION_HEADER)):
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                name = path.relative_to(project).as_posix()
                findings += [f"{name}: {problem}" for problem in lint_entry(path, folder, fields, config)]
    for key in keys(project / "decisions"):
        findings += [f"{key}: {problem}" for problem in lint_approved(project, key)]
    print("\n".join(findings) or "Everything is in order")
    return NO if findings else OK


def lint_entry(path: Path, folder: Path, fields: Table, config: Table) -> list[str]:
    key = path.relative_to(folder).as_posix().removesuffix(".md")
    if path.suffix != ".md" or "/" not in key:
        return ["not an entry. They are named <ecosystem>/<package>.md"]
    problems = []
    try:
        expected = parse_package(f"{key.split('/')[0]}:{name_of(key)}")[0]
        if expected != key:
            problems.append(f"commands look for it in {expected}.md")
    except DepbookError as error:
        problems.append(str(error))
    text = read(path)
    if re.search(r"^(<<<<<<<|>>>>>>>) ", text, re.MULTILINE):
        problems.append("an unfinished merge")
    if re.search(SECRETS, text):
        problems.append("looks like it holds a password, a token or a key")
    if fields is FACT_FIELDS:  # other projects take these
        for word in config["private_words"]:
            try:
                found = re.search(word, text)
            except re.error as error:
                raise DepbookError(f"private_words: {word}: {error}") from error
            if found:
                problems.append(f"facts must hold nothing private, but have {found[0]}")
    try:
        facts = header(path)
    except DepbookError as error:
        return [*problems, str(error).removeprefix(f"{path}: ")]
    for name, value in facts.items():
        if name not in fields:
            problems.append(f"{name} is unknown. Known: {', '.join(fields)}")
        elif type(value) is not type(fields[name]):
            problems.append(f"{name} is of the wrong type")
            facts = facts | {name: fields[name]}  # reported, so the checks below needn't trip over it
    return problems + (lint_facts(facts, config) if fields is FACT_FIELDS else lint_decision(facts))


def lint_facts(facts: Table, config: Table) -> list[str]:
    stated = facts.get("license")
    if stated and config["licenses"] and not is_license_allowed(stated, config["licenses"]):
        return [f"license {stated} isn't among those allowed: {', '.join(config['licenses'])}"]
    return []


def is_license_allowed(stated: str, allowed: list[str]) -> bool:
    """'MIT OR GPL-3.0-only' needs one of them, 'MIT AND Zlib' both."""
    if stated in allowed:
        return True
    return any(
        all(part.strip("() ") in allowed for part in re.split(r"\s+AND\s+", choice))
        for choice in re.split(r"\s+OR\s+", stated)
    )


def lint_decision(decision: Table) -> list[str]:
    problems = [f"{name} is missing" for name in ("versions", "scope", "status", "date") if not decision.get(name)]
    if decision.get("status") not in (None, "", "proposed", "approved", "rejected"):
        problems.append(f"status {decision['status']} is none of proposed, approved, rejected")
    if decision.get("scope") not in (None, "", *SCOPES):
        problems.append(f"scope {decision['scope']} is none of {', '.join(SCOPES)}")
    problems += [f"can't read the range {spec}" for spec in decision.get("versions", []) if not is_readable(spec)]
    for day in decision.get("remind", {}):
        try:
            datetime.date.fromisoformat(day)
        except ValueError:
            problems.append(f"remind: {day} is not a date")
    for name, terms in decision.get("accepted", {}).items():
        if not isinstance(terms, dict) or not terms.get("reason"):
            problems.append(f"accepted {name} has no reason")
        elif type(terms.get("until", datetime.date.min)) is not datetime.date:
            problems.append(f"accepted {name}: until is not a date")
        elif "versions" in terms and not is_readable_list(terms["versions"]):
            problems.append(f"accepted {name}: can't read its versions, a list of ranges")
    return problems


def is_readable_list(specs: typing.Any) -> bool:
    return isinstance(specs, list) and bool(specs) and all(is_readable(spec) for spec in specs)


def is_readable(spec: typing.Any) -> bool:
    """Whether check can compare with it. A plain version, a commit or a digest always works: it must be equal."""
    if not isinstance(spec, str) or re.search(r"\*|\|\||\.x\b", spec):
        return False
    if not re.match(r"[\[(~^<>=!]", spec):
        return True
    return all(number(version) or build_tag(version) for _, version in bounds(spec) or [("", "unreadable")])


def lint_approved(project: Path, key: str) -> list[str]:
    """What an approval needs beside its own file."""
    try:
        decision, why = split_entry(entry(project / "decisions", key))
        if decision.get("status") != "approved":
            return []
        copy = entry(project / "book", key)
        if not copy.exists():
            return ["approved, but the project has no facts on it. sync, or add them"]
        facts, text = split_entry(copy)
    except DepbookError:
        return []  # said above
    problems = [
        f"approved with a TODO left in {where}"
        for where, each in (("its decision", why), ("its facts", text))
        if re.search(r"^TODO:", each, re.MULTILINE)
    ]
    return problems + ([] if facts.get("license") else ["approved without a license in its facts"])


# --- Commands that change a package


def add(options: argparse.Namespace) -> int:
    """Starts a decision as proposed, and a facts entry unless a source has one."""
    key, version = parse_release(options.package)
    project = find_project()
    path = entry(project / "decisions", key)
    if path.exists():
        raise DepbookError(f"{path} exists. Change it with set, approve, reject, accept, remind or early")
    write_entry(
        path,
        {"versions": options.versions or [version], "scope": options.scope, "status": "proposed", "date": today()},
        (options.why or "TODO: why we use it, why these versions, how its advisories reach us. The ticket.") + "\n",
    )
    print(f"wrote {path}")
    whose, facts = find_facts(project, load_config(project), key)
    if facts:
        print(f"Facts: already known, from {whose}. sync copies them here")
        return OK
    # No checked date: stale lists it until someone has looked the facts up
    copy = entry(project / "book", key)
    write_entry(
        copy,
        {"repository": "", "registry": "", "feeds": [], "publisher": "", "license": "", "reviewed": version},
        "TODO: public facts only: age, maintainers, downloads, what it pulls in, provenance, advisories.\n",
    )
    print(f"wrote {copy}")
    return OK


def suggest(options: argparse.Namespace) -> int:
    """Finds what the project uses without a decision, and who has facts on it. Reads other projects' facts only."""
    project = find_project()
    config = load_config(project)
    if not config["group"]:
        print("This project has no group, so only public projects are asked: config group=work, or personal")
    wanted = wanted_facts(project, config, options.packages)
    unknown = []
    for key, versions in sorted(wanted.items()):
        whose, path = newest_facts(project, config, key)
        if not path:
            unknown.append(key)
            continue
        facts = header(path)
        reviewed = facts.get("reviewed", "")
        print(
            f"{key}: facts from {whose}, {facts.get('license') or 'no license'}, reviewed {reviewed or 'no version'}, "
            f"checked {facts.get('checked', 'never')}"
        )
        if versions and reviewed not in versions:
            print(f"    here it is {' and '.join(versions)}: look at what changed since")
        if options.copy:
            copy_proposal(project, key, versions, path)
    if wanted.keys() - set(unknown) and not options.copy:
        print("To propose these with their facts: suggest --copy. That approves nothing")
    if unknown:
        print(f"Nobody has facts on: {', '.join(unknown)}")
    if not wanted:
        print("Everything the project's files name has a decision")
    for folder, group in unwatched(project, config):
        print(f"Not asked: {folder}, group {group}. To ask it too: repos add {folder}")
    return OK


def wanted_facts(project: Path, config: Table, packages: list[str]) -> dict[str, list[str]]:
    """{key: [version]} of the packages given, else of all that the files name and nobody decided on."""
    if packages:
        named = [parse_package(package) for package in packages]
        return {key: [version] if version else [] for key, version in named}
    usage, wanted = read_usage(project, config), {}
    for each in usage.declared:
        if entry(project / "decisions", each.key).exists():
            continue
        found = wanted.setdefault(each.key, [])
        found += [
            version for version in (each.label, *sorted(usage.versions_of(each))) if version and version not in found
        ]
    return wanted


def newest_facts(project: Path, config: Table, key: str) -> tuple[str, Path] | tuple[None, None]:
    """(whose, path) of the facts checked last, this project's own among them; (None, None) when nobody has any."""
    folders = [("this project", project / "book"), *sources(project, config)]
    having = [(name, entry(folder, key)) for name, folder in folders if entry(folder, key).exists()]
    return max(having, default=(None, None), key=lambda each: checked_on(each[1]))


def copy_proposal(project: Path, key: str, versions: list[str], path: Path) -> None:
    decision, copy = entry(project / "decisions", key), entry(project / "book", key)
    if decision.exists():
        print("    has a decision here already: take replaces its facts")
        return
    if not versions:
        print("    not copied: the files don't say its version. add it with the one you use")
        return
    write_entry(
        decision,
        {"versions": versions, "scope": "build", "status": "proposed", "date": today()},
        "TODO: why we use it, why these versions, how its advisories reach us. The ticket.\n",
    )
    print(f"    wrote {decision}")
    if not copy.exists():
        write(copy, read(path))
        write_state(project, read_state(project) | {key: digest(read(copy))})
        print(f"    wrote {copy}")


def unwatched(project: Path, config: Table) -> list[tuple[Path, str]]:
    """[(folder, group)] of projects next to the known ones that this one could read, but that aren't on the list."""
    known = {folder.resolve() for folder in load_repos().values()} | {project.parent.resolve()}
    found = []
    for path in sorted({path for folder in known for path in folder.parent.glob("*/.depbook")}):
        if not path.is_dir() or path.resolve() == home().resolve() or path.parent.resolve() in known:
            continue
        try:
            theirs = load_config(path)
        except DepbookError:
            continue  # its own commands say what is wrong with it
        if theirs["public"] or (config["group"] and theirs["group"] == config["group"]):
            found.append((path.parent, theirs["group"] or "not set"))
    return found


def change_decision(package: str, change: Callable[[Table], object], text: str = "") -> int:
    """Applies change to the decision's header, adds the text below it, and prints the new header."""
    key, _ = parse_package(package)
    path = entry(find_project() / "decisions", key)
    if not path.exists():
        raise DepbookError(f"This project has no decision on {key}. Start one with add")
    decision, body = split_entry(path)
    change(decision)
    write_entry(path, decision, f"{body.rstrip()}\n\n{text}\n" if text else body)
    print(f"{key}\n{dump_toml(decision)}", end="")
    return OK


def approve(options: argparse.Namespace) -> int:
    versions = {"versions": options.versions} if options.versions else {}
    return change_decision(
        options.package, lambda decision: decision.update(versions, status="approved", date=today()), options.why
    )


def reject(options: argparse.Namespace) -> int:
    return change_decision(
        options.package,
        lambda decision: decision.update(status="rejected", date=today()),
        f"**Rejected {today()}:** {options.why}",
    )


def accept(options: argparse.Namespace) -> int:
    def change(decision: Table) -> None:
        table = decision.setdefault("accepted", {})
        if options.drop:
            drop(table, options.advisory)
            return
        if not options.reason:
            raise DepbookError("Say why it doesn't count for us")
        until = {"until": parse_day(options.until)} if options.until else {}
        versions = {"versions": options.versions} if options.versions else {}
        table[options.advisory] = until | versions | {"reason": options.reason}

    return change_decision(options.package, change)


def remind(options: argparse.Namespace) -> int:
    day = str(parse_day(options.day))

    def change(decision: Table) -> None:
        table = decision.setdefault("remind", {})
        if options.drop:
            drop(table, day)
            return
        if not options.text:
            raise DepbookError("Remind of what?")
        table[day] = f"{table[day]}; {options.text}" if day in table else options.text

    return change_decision(options.package, change)


def early(options: argparse.Namespace) -> int:
    _, version = parse_release(options.package)

    def change(decision: Table) -> None:
        table = decision.setdefault("early", {})
        if options.drop:
            drop(table, version)
            return
        if not options.reason:
            raise DepbookError("Say why it can't wait")
        table[version] = options.reason

    return change_decision(options.package, change)


def drop(table: Table, name: str) -> None:
    if name not in table:
        raise DepbookError(f"{name} isn't there. There are: {', '.join(table) or 'none'}")
    del table[name]


def set_fields(options: argparse.Namespace) -> int:
    values = parse_values(options.values, FACT_FIELDS | DECISION_FIELDS)
    facts = {name: value for name, value in values.items() if name in FACT_FIELDS}
    decided = {name: value for name, value in values.items() if name in DECISION_FIELDS}
    key, _ = parse_package(options.package)
    copy = entry(find_project() / "book", key)
    if facts and not copy.exists():
        raise DepbookError(f"This project has no copy of the facts on {key}. Get one with sync, or start one with add")
    if "versions" in decided:  # a new range is a new question
        decided |= {"status": "proposed", "date": today()}
    if decided:
        change_decision(options.package, lambda decision: decision.update(decided))
    if facts:
        known, text = split_entry(copy)
        write_entry(copy, known | facts, text)
        print(f"{key}\n{dump_toml(known | facts)}", end="")
    return OK


def remove(options: argparse.Namespace) -> int:
    """Forgets a package in this project. Other projects and the shared facts keep theirs."""
    key, _ = parse_package(options.package)
    project = find_project()
    files = [path for path in (entry(project / "decisions", key), entry(project / "book", key)) if path.exists()]
    if not files:
        raise DepbookError(f"{key} isn't in this project")
    for path in files:
        path.unlink()
        print(f"removed {path}")
    state = read_state(project)
    if state.pop(key, None):
        write_state(project, state)
    return OK


# --- Commands on sharing


def sync(options: argparse.Namespace) -> int:
    """Two-way with the group's shared facts, if the home folder has them. From other projects it only takes, and only
    what was checked later than ours; nothing is written to them. Decisions are read only for their names."""
    project = find_project()
    config = load_config(project)
    group_of(config)
    book, shared = project / "book", shared_book(config)
    others = [source for source in sources(project, config) if source[1] != shared]
    state = read_state(project)
    conflicts = 0
    for key in sorted({*keys(book), *keys(project / "decisions")}):
        here, there = entry(book, key), entry(shared, key) if shared else None
        ours = read(here) if here.exists() else None
        theirs = read(there) if there and there.exists() else None
        action, result, whose = "", ours, "shared"
        if shared and ours != theirs:
            action = direction(ours, theirs, state.get(key))
            result = theirs if action == "pull" else ours
        found = [
            (checked_on(entry(folder, key)), name, read(entry(folder, key)))
            for name, folder in others
            if entry(folder, key).exists()
        ]
        newest = max(found, default=None, key=lambda each: each[0])
        if newest and action != "CONFLICT" and newest[2] != result:
            if result is None:
                action, result, whose = "copy", newest[2], newest[1]
            elif newest[0] > (checked_on(there) if there and result != ours else checked_on(here)):
                # Ours may be replaced only if it came from a source and hasn't changed since
                known = result == theirs or digest(result) == state.get(key)
                action, whose = "pull" if known else "CONFLICT", newest[1]
                result = newest[2] if known else result
        if result is None:
            print(f"missing   {key}: decided here, but nobody has facts on it")
            continue
        if action:
            print(f"{action:<9} {key}{' to' if action == 'push' else ':' if action == 'CONFLICT' else ' from'} {whose}")
        if action == "CONFLICT":
            conflicts += 1
            continue
        if shared or result in [text for _, _, text in found]:
            state[key] = digest(result)
        if not options.dry_run:
            for path in filter(None, (here, there)):
                if not path.exists() or read(path) != result:
                    write(path, result)
    if not options.dry_run:
        write_state(project, state)
    if conflicts:
        print(
            f"{conflicts} changed here and there, or removed from the shared facts. Use take, or merge theirs into "
            "ours and: set <package> checked=today. To drop one: remove"
        )
        return NO
    return OK


def checked_on(path: Path) -> datetime.date:
    return header(path).get("checked") or datetime.date.min


def take(options: argparse.Namespace) -> int:
    """Replaces our facts with one source's, whatever changed here."""
    key, _ = parse_package(options.package)
    project = find_project()
    config = load_config(project)
    known = dict(sources(project, config))
    if options.source not in known or not entry(known[options.source], key).exists():
        having = [name for name, folder in known.items() if entry(folder, key).exists()]
        raise DepbookError(f"{options.source} has no {key} for this project. These do: {', '.join(having) or 'none'}")
    text = read(entry(known[options.source], key))
    for folder in filter(None, (project / "book", shared_book(config))):
        write(entry(folder, key), text)
    write_state(project, read_state(project) | {key: digest(text)})
    print(f"took {key} from {options.source}")
    return OK


def read_state(project: Path) -> dict[str, str]:
    """What each entry was at its last sync, so we can tell which side changed since."""
    path = project / "sync.json"
    return json.loads(read(path)) if path.exists() else {}


def write_state(project: Path, state: dict[str, str]) -> None:
    write(project / "sync.json", json.dumps(state, indent=2, sort_keys=True) + "\n")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def direction(ours: str | None, theirs: str | None, last: str | None) -> str:
    if ours is None:
        return "pull"
    if theirs is None:
        return "CONFLICT" if last else "push"
    if digest(ours) == last:
        return "pull"
    if digest(theirs) == last:
        return "push"
    return "CONFLICT"


def repos(options: argparse.Namespace) -> int:
    project = nearest_project()
    readable = dict(sources(project, load_config(project)))
    print(f"In {repos_file()}:")
    for name, folder in load_repos().items():
        if not (folder / ".depbook").is_dir():
            print(f"{name}: {folder}, NO .depbook FOLDER")
            continue
        print(describe(name, folder / ".depbook", readable))
    for group in shared_groups():
        print(describe(f"shared {group}", home() / group, readable))
    return OK


def describe(name: str, folder: Path, readable: Iterable[str]) -> str:
    settings = load_config(folder)
    group = folder.name if name.startswith("shared ") else settings["group"]
    return (
        f"{name}: {folder}, group {group or 'NOT SET'}"
        f"{', public' if settings['public'] else ''}, {len(keys(folder / 'book'))} packages"
        f"{', read here' if name in readable else ''}"
    )


def repos_add(options: argparse.Namespace) -> int:
    folder = Path(options.folder).resolve()
    if not (folder / ".depbook").is_dir():
        raise DepbookError(f"{folder} has no .depbook folder: install depbook there first")
    known = load_repos()
    if known.get(folder.name, folder) != folder:
        raise DepbookError(f"{known[folder.name]} is already watched as {folder.name}")
    save_repos(known | {folder.name: folder})
    return repos(options)


def repos_remove(options: argparse.Namespace) -> int:
    known = load_repos()
    drop(known, options.name)
    save_repos(known)
    print(f"No longer watching {options.name}. Its files stay")
    return OK


def share(options: argparse.Namespace) -> int:
    """Makes ~/.depbook a folder with the group's shared facts. The list of projects moves into it."""
    if not re.fullmatch(r"\w[\w-]*", options.group):
        raise DepbookError("Give the group a plain name")
    if not home().is_dir():
        known = load_repos()
        home().unlink(missing_ok=True)
        home().mkdir(parents=True)
        save_repos(known)
    folder = home() / options.group
    (folder / "book").mkdir(parents=True, exist_ok=True)
    if options.public:
        write(folder / "config.toml", dump_toml(own_config(folder) | {"public": True}))
    print(f"{folder}{', public' if load_config(folder)['public'] else ''}")
    return OK


# --- Commands on the project's setup


def config_command(options: argparse.Namespace) -> int:
    project = find_project()
    if options.values:
        own = own_config(project) | parse_values(options.values, CONFIG)
        write(project / "config.toml", dump_toml(own))
    print(dump_toml(load_config(project)), end="")
    return OK


def install(options: argparse.Namespace) -> int:
    """Copies this tool into a project and creates its .depbook folder."""
    root = Path(options.project).resolve()
    if not root.is_dir() or root == HERE:
        raise DepbookError(f"Not a project folder: {root}")
    copy_tool(tool_in(HERE), root / TOOL_FOLDER)
    project = root / ".depbook"
    project.mkdir(exist_ok=True)
    if options.group:
        write(project / "config.toml", dump_toml(own_config(project) | {"group": options.group}))
    if not load_config(project)["group"]:
        print("Next, in the project: config group=work, or personal")
    return OK


def update(options: argparse.Namespace) -> int:
    """Replaces this project's copy of the tool with GitHub's, or with a clone's. Nothing downloaded is run."""
    project = find_project()
    if options.clone:
        files, source = tool_in(Path(options.clone)), options.clone
    else:
        files, source = tool_on_github(load_config(project)["update_from"], options.ref)
    print(f"depbook from {source}")
    copy_tool(files, project.parent / TOOL_FOLDER)
    return OK


def tool_in(folder: Path) -> dict[str, str]:
    missing = [name for name in TOOL if not (folder / name).is_file()]
    if missing:
        raise DepbookError(f"Not a copy of depbook: {folder} has no {', '.join(missing)}")
    return {name: read(folder / name) for name in TOOL}


def tool_on_github(repository: str, ref: str) -> tuple[dict[str, str], str]:
    """Every file at one commit, so a push in between can't mix two versions."""
    base = f"{GITHUB_API}repos/{repository}"
    try:
        commit = fetch(f"{base}/commits/{urllib.parse.quote(ref, safe='')}")[0]["sha"]
        files = {name: fetch(f"{base}/contents/{name}?ref={commit}")[0]["content"] for name in TOOL}
    except (OSError, ValueError) as error:
        raise DepbookError(f"github.com/{repository} at {ref}: {error}. A private one needs GITHUB_TOKEN") from error
    decoded = {name: base64.b64decode(content).decode().replace("\r\n", "\n") for name, content in files.items()}
    return decoded, f"https://github.com/{repository}/tree/{commit}"


def copy_tool(files: dict[str, str], folder: Path) -> None:
    changed = [name for name, text in files.items() if not (folder / name).exists() or read(folder / name) != text]
    for name in changed:
        write(folder / name, files[name])
        print(f"wrote {folder / name}")
    print("Review the diff before you commit it" if changed else "Already up to date")


# --- The command line


def version_text() -> str:
    """Copies between two releases share a number, so also what git calls this very file."""
    script = read(Path(__file__)).encode()
    blob = hashlib.sha1(b"blob %d\0" % len(script) + script, usedforsecurity=False).hexdigest()
    return f"depbook {VERSION}, git blob {blob[:12]}"


def help_command(options: argparse.Namespace) -> int:
    build_parser().parse_args([*options.command, "--help"])  # prints and exits
    return OK


HELP_END = """
examples:
  depbook check npm:vite@7.3.8
  depbook add npm:vite@7.3.8 --versions "~7.3.8" --why "builds the web pages"
  depbook audit

exit codes: 0 fine, 1 no, 2 can't tell or a wrong command
one command: depbook help <command>
all the rest: SKILL.md beside this script, https://github.com/theaspect/depbook
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="depbook",
        usage="depbook <command> [options]",
        description="What you know about each dependency, and what this project decided about it.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=version_text())
    # argparse can't group commands, so the overview is written here
    commands = parser.add_subparsers(prog="depbook", metavar="command", help=argparse.SUPPRESS)
    overview: list[str] = []

    def section(title: str) -> None:
        overview.append(f"\n{title}:")

    def command(
        name: str, run: Callable[..., int], text: str, *positional: str, group: typing.Any = commands
    ) -> argparse.ArgumentParser:
        added = group.add_parser(name, help=text, description=text)
        if group is commands:
            overview.append(f"  {name:<11} {text}")
        added.set_defaults(run=run)
        for argument in positional:
            added.add_argument(argument)
        return added

    section("look up")
    command("show", show, "print one package's decision and facts", "package")
    command("list", list_entries, "one line per package").add_argument(
        "text", nargs="?", default="", help="only lines containing this"
    )
    command("check", check, "is this version approved, old enough, free of advisories and signs of a hijack", "package")
    asking = command("advisories", advisories, "ask OSV and the projects' own feeds")
    asking.add_argument("packages", nargs="*", help="npm:vite@7.3.8 ... (default: every reviewed version here)")
    asking.add_argument("--used", action="store_true", help="every version the project uses, with all it brings along")
    command("stale", stale, "due reminders, old facts, waiting proposals, expired acceptances")

    section("check the whole project")
    auditing = command("audit", audit, "is everything the project uses approved")
    for each in (asking, auditing):
        running = each.add_mutually_exclusive_group()
        running.add_argument("--no-gradle", action="store_true", help="only read the files, run nothing")
        running.add_argument("--run-gradle", action="store_true", help="run Gradle even with unapproved plugins")
        each.add_argument("--offline", action="store_true", help="let Gradle use only what it has already downloaded")
    command("lint", lint, "are the files in order: headers, ranges, missing facts, secrets. Offline")

    section("decide")
    adding = command("add", add, "start a proposed decision and its facts", "package")
    adding.add_argument("--scope", choices=SCOPES, default="build")
    suggesting = command("suggest", suggest, "who has facts on what this project uses without a decision")
    suggesting.add_argument("packages", nargs="*", help="npm:vite ... (default: all that the project's files name)")
    suggesting.add_argument("--copy", action="store_true", help="propose them here, with those facts")
    approving = command("approve", approve, "record the user's yes", "package")
    for each in (adding, approving):
        each.add_argument("--versions", action="append", help="a range, repeatable (default for add: that version)")
        each.add_argument("--why", help="text for the decision")
    command("reject", reject, "record the user's no", "package", "why")
    accepting = command("accept", accept, "an advisory or a warning that doesn't count for us", "package", "advisory")
    accepting.add_argument("reason", nargs="?")
    accepting.add_argument("--until", help="YYYY-MM-DD, from when it counts again")
    accepting.add_argument("--versions", action="append", help="a range, repeatable: it counts again for any other")
    reminding = command("remind", remind, "a note stale shows from that day on", "package", "day")
    reminding.add_argument("text", nargs="?")
    hurrying = command("early", early, "let one version skip the waiting time", "package")
    hurrying.add_argument("reason", nargs="?")
    for each in (accepting, reminding, hurrying):
        each.add_argument("--drop", action="store_true", help="take it back")
    command("set", set_fields, "change fields of the facts or the decision", "package").add_argument(
        "values", nargs="+", metavar="name=value", help=f"one of: {', '.join(FACT_FIELDS | DECISION_FIELDS)}"
    )
    command("remove", remove, "forget a package in this project; others keep their facts", "package")

    section("share and set up")
    command("sync", sync, "exchange facts, never decisions").add_argument(
        "--dry-run", action="store_true", help="only say what would be copied"
    )
    command("take", take, "replace our facts with one source's", "package", "source")
    watched = command("repos", repos, "the projects and shared facts this machine knows").add_subparsers(
        metavar="action"
    )
    command("add", repos_add, "watch a project for newer facts", "folder", group=watched)
    command("remove", repos_remove, "stop watching one; its files stay", "name", group=watched)
    command("share", share, "keep a group's shared facts in the home folder", "group").add_argument(
        "--public", action="store_true", help="let other groups take them"
    )

    command("config", config_command, "show or change the project's settings").add_argument(
        "values", nargs="*", metavar="name=value"
    )
    command("install", install, "copy depbook into a project", "project").add_argument(
        "--group", help="the project's group, such as work or personal"
    )
    updating = command("update", update, "bring this project's copy of depbook up to date from GitHub")
    updating.add_argument("--ref", default="main", help="a branch, tag or commit (default: main)")
    updating.add_argument("--clone", help="read this local clone instead of GitHub")
    command("help", help_command, "this text, or one command's options").add_argument("command", nargs="*")
    parser.epilog = "\n".join(overview).lstrip() + "\n" + HELP_END
    return parser


def main(arguments: Sequence[str] | None = None) -> int:
    parser = build_parser()
    options = parser.parse_args(arguments)
    if "run" not in options:  # not OK: a check that lost its name must not pass
        parser.print_help()
        return UNSURE
    try:
        return options.run(options)
    except DepbookError as error:
        print(error, file=sys.stderr)
        return UNSURE


def run() -> int:
    """The depbook command of the PyPI package."""
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows pipes default to the ANSI code page
    return main()


if __name__ == "__main__":
    sys.exit(run())
