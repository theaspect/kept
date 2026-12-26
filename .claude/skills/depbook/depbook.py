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
import json
import os
import re
import sys
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path

OK, NO, UNSURE = 0, 1, 2  # exit codes; UNSURE is also argparse's code for a usage error
HERE = Path(__file__).resolve().parent
TOOL = ("depbook.py", "SKILL.md", "LICENSE")  # what install and update copy into a project
TOOL_FOLDER = ".claude/skills/depbook"
GITHUB_API = "https://api.github.com/"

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
}

# What the set command may change, by the file it is in. A field's example value gives its type
FACT_FIELDS = {"repository": "", "registry": "", "feeds": [], "publisher": "", "license": "", "reviewed": "",
               "checked": datetime.date.min}
DECISION_FIELDS = {"versions": [], "scope": "", "min_age_days": 0}


class DepbookError(Exception):
    """A problem the user can fix; printed without a traceback."""


# --- Packages and files

def parse_package(text):
    """'npm:vite@7.3.8' -> ('npm/vite', '7.3.8'); the version is None when there is none."""
    ecosystem, _, name = text.partition(":")
    at = name.rfind("@")
    version = None
    if at > 0:  # an @ at 0 is an npm scope
        name, version = name[:at], name[at + 1:]
    ecosystem = ecosystem.lower()
    if ecosystem == "maven":
        name = name.replace(":", "/")
    if ecosystem == "pypi":
        name = re.sub(r"[-_.]+", "-", name).lower()
    key = f"{ecosystem}/{name}"
    parts = key.split("/")
    # Each part becomes a folder or file name, so nothing that could leave the book
    if len(parts) < 2 or version == "" or any(not re.fullmatch(r"@?\w[\w.+~-]*", part) for part in parts):
        raise DepbookError(f"Not a package: {text}. Write npm:vite, maven:group:artifact or pypi:ruff, "
                           "with @version where one is needed")
    return key, version


def parse_release(text):
    key, version = parse_package(text)
    if not version:
        raise DepbookError(f"Which version? Write {text}@<version>")
    return key, version


def name_of(key):
    """The package's name as its registry and the advisories write it."""
    ecosystem, name = key.split("/", 1)
    return name.replace("/", ":") if ecosystem == "maven" else name


def entry(folder, key):
    return folder / f"{key}.md"


def keys(folder):
    return sorted(path.relative_to(folder).as_posix()[:-3] for path in folder.rglob("*.md"))


def read(path):
    return path.read_text(encoding="utf-8")  # universal newlines, so CRLF checkouts compare equal


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def load_toml(path, text=None):
    try:
        return tomllib.loads(read(path) if text is None else text)
    except tomllib.TOMLDecodeError as error:
        raise DepbookError(f"{path}: {error}") from error


def dump_toml(facts):
    """Tables last, one line per key, so each change is one line of a diff."""
    lines = [f"{name} = {toml_value(value)}" for name, value in facts.items() if not isinstance(value, dict)]
    for name, table in facts.items():
        if isinstance(table, dict) and table:
            lines += [f"[{name}]", *(f"{json.dumps(key)} = {toml_value(value)}" for key, value in table.items())]
    return "".join(f"{line}\n" for line in lines)


def toml_value(value):
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return f"[{', '.join(map(toml_value, value))}]"
    if isinstance(value, dict):
        return f"{{ {', '.join(f'{key} = {toml_value(each)}' for key, each in value.items())} }}"
    return str(value)  # numbers and dates


def split_entry(path):
    """An entry's header, the TOML between its two +++ lines, and its text."""
    match = re.match(r"\+\+\+\n(.*?)^\+\+\+$\n?", read(path), re.DOTALL | re.MULTILINE)
    if not match:
        raise DepbookError(f"{path}: no +++ header")
    return load_toml(path, match[1]), read(path)[match.end():]


def header(path):
    return split_entry(path)[0]


def write_entry(path, facts, text):
    write(path, f"+++\n{dump_toml(facts)}+++\n{text}")


def today():
    return datetime.date.today()


def parse_day(text):
    try:
        return today() if text == "today" else datetime.date.fromisoformat(text)
    except ValueError as error:
        raise DepbookError(f"Not a date: {text}. Write YYYY-MM-DD or today") from error


def parse_values(assignments, fields):
    """['license=MIT', 'versions=~1.2', 'versions=~2.0'] -> values of the fields' types; repeat a list's name."""
    values = {}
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

def find_project(required=True):
    """The nearest .depbook folder, here or above. The home folder's is no project."""
    here = Path.cwd()
    for folder in (here, *here.parents):
        if (folder / ".depbook").is_dir() and (folder / ".depbook").resolve() != home().resolve():
            return folder / ".depbook"
    if required:
        raise DepbookError("No .depbook folder here or above. Run install <project> first")
    return None


def own_config(project):
    path = project / "config.toml"
    own = load_toml(path) if path.exists() else {}
    for name, value in own.items():
        if name not in CONFIG or type(value) is not type(CONFIG[name]):
            raise DepbookError(f"{path}: {name} is unknown or of the wrong type. Known: {', '.join(CONFIG)}")
    return own


def load_config(project):
    own = own_config(project) if project else {}
    return CONFIG | own | {"osv_ecosystems": CONFIG["osv_ecosystems"] | own.get("osv_ecosystems", {})}


def home():
    return Path(os.environ.get("DEPBOOK_HOME") or Path.home() / ".depbook")


def repos_file():
    return home() / "repos.toml" if home().is_dir() else home()


def load_repos():
    """{name: folder} of the projects this machine watches."""
    path = repos_file()
    repos = load_toml(path).get("repos", {}) if path.exists() else {}
    return {name: Path(folder) for name, folder in repos.items()}


def save_repos(repos):
    write(repos_file(), dump_toml({"repos": {name: str(folder) for name, folder in repos.items()}}))


def shared_groups():
    """The groups that keep shared facts in the home folder."""
    return sorted(path.parent.name for path in home().glob("*/book")) if home().is_dir() else []


def group_of(config):
    if not config["group"]:
        raise DepbookError("Which group is this project in? Say it once: config group=work, or personal")
    return config["group"]


def shared_book(config):
    """The home folder's facts of the project's group, or None."""
    return home() / config["group"] / "book" if config["group"] in shared_groups() else None


def sources(project, config):
    """[(name, book folder)] this project may take facts from: its group's, and those other groups made public."""
    found = [(f"shared {group}", home() / group) for group in shared_groups()]
    found = [(name, folder / "book") for name, folder in found
             if folder.name == config["group"] or load_config(folder)["public"]]
    for name, folder in load_repos().items():
        theirs = folder / ".depbook"
        if not theirs.is_dir() or (project and theirs.resolve() == project.resolve()):
            continue
        settings = load_config(theirs)
        if settings["public"] or (config["group"] and settings["group"] == config["group"]):
            found.append((name, theirs / "book"))
    # The group's shared facts first
    return sorted(found, key=lambda source: source[1] != shared_book(config))


def find_facts(project, config, key):
    """Where the package's facts are: (whose, path), the project's own first; (None, None) when nowhere."""
    own = [("this project", project / "book")] if project else []
    for name, folder in own + sources(project, config):
        if entry(folder, key).exists():
            return name, entry(folder, key)
    return None, None


def facts_of(project, config, key):
    path = find_facts(project, config, key)[1]
    return header(path) if path else {}


# --- Versions

def number(version):
    """'4.1.137.Final' -> ((4, 1, 137), False); True for a suffix whose order we'd have to guess, such as -rc1.

    None when it isn't a version: a commit, a word, 4.1.x.
    """
    match = re.fullmatch(r"v?(\d+(?:\.\d+)*)(?:\.(?:Final|RELEASE|GA)"
                         r"|([-+]\w[\w.+-]*|\.(?!x\b)[A-Za-z][\w.+-]*|(?:a|b|rc)\d+))?", version.strip())
    if not match:
        return None
    parts = [int(part) for part in match[1].split(".")]
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts), bool(match[2])


def bounds(spec):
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
        return [(">=", spec[1:]), ("<", ".".join(map(str, (*parts[:fixed - 1], parts[fixed - 1] + 1))))]
    if re.match(r"[<>=!]", spec):  # pip, and GitHub's advisories, some with a space for the comma: >=2.7.0 <=2.9.16
        spec = re.sub(r"(?<=\w)\s+(?=[<>=!])", ",", spec)
        clauses = [re.fullmatch(r"\s*(>=|<=|==|!=|>|<|=)\s*([^\s<>=!~]+)\s*", clause) for clause in spec.split(",")]
        return [(clause[1], clause[2]) for clause in clauses] if all(clauses) else None
    return [("==", spec)] if spec else None


def holds(version, operator, bound):
    """True, False, or None when we can't tell."""
    ours, theirs = number(version), number(bound)
    if ours is None or theirs is None:
        return None
    if ours[0] == theirs[0] and (ours[1] or theirs[1]) and version != bound:
        return None  # 1.5.0-rc1 against 1.5.0
    difference = (ours[0] > theirs[0]) - (ours[0] < theirs[0])
    return {">=": difference >= 0, "<=": difference <= 0, ">": difference > 0, "<": difference < 0,
            "!=": difference != 0}.get(operator, difference == 0)


def in_range(version, spec):
    """True, False, or None when we can't tell."""
    if version == spec:  # also a commit, a digest or a tag
        return True
    found = bounds(spec)
    if not found:
        return None
    return together([holds(version, operator, bound) for operator, bound in found], all_of=True)


def together(answers, all_of):
    """all() or any() where None is "can't tell"."""
    decisive = not all_of
    if decisive in answers:
        return decisive
    return None if None in answers else all_of


# --- Advisories. Sources lag, contradict each other and go out of date, so each one's answer is kept and shown

def osv_reports(url, ecosystem, name, version):
    """What one OSV database lists for this version, or for the package when there is none."""
    query = {"package": {"ecosystem": ecosystem, "name": name}} | ({"version": version} if version else {})
    found = []
    while True:
        answer, _ = fetch(f"{url.rstrip('/')}/v1/query", query)
        found += answer.get("vulns", [])
        if not answer.get("next_page_token"):
            break
        query["page_token"] = answer["next_page_token"]
    reports = []
    for advisory in found:
        if advisory.get("withdrawn"):
            continue
        fixes = {event["fixed"] for affected in advisory.get("affected", [])
                 if affected.get("package", {}).get("name", "").lower() == name.lower()
                 for versions in affected.get("ranges", []) if versions.get("type") != "GIT"
                 for event in versions.get("events", []) if "fixed" in event}
        reports.append(report(advisory["id"], advisory.get("aliases"), True, fixes, advisory.get("summary"),
                              (advisory.get("database_specific") or {}).get("severity"), advisory.get("modified")))
    return reports


def feed_reports(repository, name, version):
    """What a project's own feed (its GitHub Security tab) says about this version, and which packages it names."""
    reports, named = [], set()
    for advisory in feed(repository):
        packages = [(item.get("package") or {}, item) for item in advisory.get("vulnerabilities") or []]
        named |= {package.get("name") for package, _ in packages if package.get("name")}
        ours = [item for package, item in packages if (package.get("name") or "").lower() == name.lower()]
        if not ours or advisory.get("withdrawn_at"):
            continue
        ranges = [item.get("vulnerable_version_range") or "" for item in ours]
        affected = together([in_range(version, each) for each in ranges], all_of=False)
        fixes = {item["patched_versions"] for item in ours if item.get("patched_versions")}
        reports.append(report(advisory["ghsa_id"], [advisory.get("cve_id")], affected, fixes, advisory.get("summary"),
                              advisory.get("severity"), advisory.get("updated_at")))
    return reports, named


def report(identifier, aliases, affected, fixes, summary, severity, changed):
    severity = (severity or "severity unknown").lower().replace("moderate", "medium")
    in_order = sorted(fixes, key=lambda fix: (number(fix) or ((),))[0])
    fixed = f"fixed in {', '.join(in_order)}" if fixes else "no fix named"
    return {"id": identifier, "names": {identifier, *filter(None, aliases or [])}, "affected": affected,
            "summary": summary, "severity": severity, "fixes": fixes,
            "details": f"{severity}, {fixed}, changed {(changed or 'at an unknown time')[:10]}"}


@functools.cache  # one repository serves many packages
def feed(repository):
    url = f"{GITHUB_API}repos/{repository}/security-advisories?per_page=100"
    found = []
    while url:
        page, headers = fetch(url)
        found += page
        following = re.search(r'<([^>]+)>; rel="next"', headers.get("Link") or "")
        url = following[1] if following else None
    return found


def fetch(url, body=None, head=False):
    """The JSON answer, None for head, and the headers. Only GitHub gets the token: without it, 60 calls an hour."""
    headers = {"Content-Type": "application/json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and url.startswith(GITHUB_API):
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body else None
    request = urllib.request.Request(url, data, headers, method="HEAD" if head else None)
    with urllib.request.urlopen(request, timeout=30) as response:
        return None if head else json.load(response), response.headers


def feeds_of(key, facts):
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


def report_advisories(key, version, facts, config, accepted=()):
    """Asks every source and prints what each says. NO when any lists an advisory that isn't accepted, else UNSURE when
    a source failed, couldn't be compared, or none could answer."""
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
        elif named:
            notes.append(f"{source}: its advisories name other packages: {', '.join(sorted(named)[:5])}"
                         f"{' ...' if len(named) > 5 else ''}")
        else:  # it may publish them elsewhere, so this isn't "clean"
            notes.append(f"{source}: publishes no advisories there")
    if not repositories:
        notes.append("the project's own feed: unknown, set repository or feeds in its book entry")
    notes += [f"read by hand: {page}" for page in pages]

    groups = [group for group in same_advisory(answers) if any(each["affected"] is not False for _, each in group)]
    asked = ", ".join(answers) or "nobody could answer"
    print(f"Advisories for {key}@{version}: {len(groups) or 'none'} (asked: {asked})")
    verdicts = {OK if answers and not failed else UNSURE}
    for group in groups:
        identifier = min((each["id"] for _, each in group), key=lambda text: (not text.startswith("GHSA"), text))
        is_accepted = any(each["names"] & set(accepted) for _, each in group)
        lines = [f"    {source}: {says(each)}" for source, each in group]
        silent = [source for source in answers if source not in {source for source, _ in group}]
        lines += [f"    {source}: doesn't list it for this version" for source in silent]
        disagree = silent or any(each["affected"] is not True for _, each in group)
        marks = (" [accepted]" if is_accepted else "") + (" [SOURCES DISAGREE]" if disagree else "")
        print(f"  {identifier}{marks} {next((each['summary'] for _, each in group if each['summary']), '')}")
        print("\n".join(lines))
        if not is_accepted:
            verdicts.add(NO if any(each["affected"] for _, each in group) else UNSURE)
    for note in notes:
        print(f"  {note}")
    return worst(verdicts)


def says(each):
    verdict = {True: "affected", False: "NOT affected", None: "can't compare its range"}[each["affected"]]
    return f"{each['id']} {verdict}, {each['details']}"


def same_advisory(answers):
    """Groups the reports that share an id or alias: [[(source, report)]]."""
    groups = []
    for source, reports in answers.items():
        for each in reports:
            matching = [group for group in groups if any(each["names"] & other["names"] for _, other in group)]
            groups = [group for group in groups if group not in matching]
            groups.append([*(item for group in matching for item in group), (source, each)])
    return groups


def worst(verdicts):
    return NO if NO in verdicts else max(verdicts)


# --- Release age

def release_date(key, version):
    """When the registry published this version; None when we have no registry to ask or it doesn't say."""
    ecosystem, name = key.split("/", 1)
    quoted = urllib.parse.quote(version, safe="")
    if ecosystem == "npm":
        published = fetch(f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}")[0]["time"].get(version)
    elif ecosystem == "pypi":
        files = fetch(f"https://pypi.org/pypi/{name}/{quoted}/json")[0]["urls"]
        # The last file, since one can be added to an old release
        published = max((file["upload_time_iso_8601"] for file in files), default=None)
    elif ecosystem == "maven":
        group, artifact = name.split("/")
        url = f"https://repo1.maven.org/maven2/{group.replace('.', '/')}/{artifact}/{quoted}/{artifact}-{quoted}.pom"
        modified = fetch(url, head=True)[1].get("Last-Modified")
        return email.utils.parsedate_to_datetime(modified) if modified else None
    elif ecosystem == "github":
        repository = "/".join(name.split("/")[:2])
        published = fetch(f"{GITHUB_API}repos/{repository}/releases/tags/{quoted}")[0].get("published_at")
    else:
        return None
    return datetime.datetime.fromisoformat(published) if published else None


def report_age(key, version, decision, config):
    """NO while the release is too new, UNSURE when nobody says how old it is."""
    reason = decision.get("early", {}).get(version)
    if reason:
        print(f"Age: allowed early: {reason}")
        return OK
    wait = decision.get("min_age_days", config["min_age_days"])
    if not wait:
        print("Age: no wait is set")
        return OK
    try:
        released, problem = release_date(key, version), "no registry says when it was released"
    except (OSError, ValueError, KeyError) as error:
        released, problem = None, f"no answer ({error})"
    if not released:
        print(f"Age: {problem}. Look it up: it must be {wait} days old")
        return UNSURE
    age = (datetime.datetime.now(datetime.timezone.utc) - released).days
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


def critical_fixes(key, version, config):
    """The critical advisories this very version fixes, by the OSV databases alone. Whoever hijacks a project could also
    write its feed, so that one can't shorten the wait."""
    ecosystem = config["osv_ecosystems"].get(key.split("/")[0])
    found = set()
    for url in config["osv_urls"] if ecosystem else []:
        try:
            reports = osv_reports(url, ecosystem, name_of(key), None)
        except (OSError, ValueError):
            continue  # then the full wait stands
        found |= {each["id"] for each in reports if each["severity"] == "critical"
                  and number(version) in [number(fix) for fix in each["fixes"]]}
    return sorted(found) if number(version) else []


# --- Commands that read

def show(options):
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


def list_entries(options):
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


def check(options):
    key, version = parse_release(options.package)
    project = find_project()
    config = load_config(project)
    path = entry(project / "decisions", key)
    decision = header(path) if path.exists() else {}
    accepted = {name for name, terms in decision.get("accepted", {}).items() if not expired(terms)}
    return worst({approval(decision, version), report_age(key, version, decision, config),
                  report_advisories(key, version, facts_of(project, config, key), config, accepted)})


def expired(terms):
    """An accepted advisory counts again from its until day on."""
    return "until" in terms and terms["until"] <= today()


def approval(decision, version):
    if not decision:
        print("Not approved: this project has no decision")
        return NO
    versions = decision.get("versions", [])
    if decision.get("status") != "approved":
        print(f"Not approved: the decision is '{decision.get('status')}'")
        return NO
    answer = together([in_range(version, spec) for spec in versions], all_of=False)
    if answer and (number(version) or ((), False))[1] and version not in versions:
        answer = None  # a range doesn't approve its pre-releases
    if answer:
        print(f"Approved: {' or '.join(versions)}, {decision.get('date')}")
        return OK
    if answer is None:
        print(f"Can't tell: compare {version} with {' or '.join(versions)} by hand")
        return UNSURE
    print(f"Not approved: {version} is outside {' or '.join(versions) or 'every range: none is given'}")
    return NO


def advisories(options):
    project = find_project(required=not options.packages)
    config = load_config(project)
    if options.packages:
        wanted = [parse_package(package) for package in options.packages]
    else:
        wanted = [(key, header(entry(project / "book", key)).get("reviewed")) for key in keys(project / "book")]
    verdicts = {OK}
    for key, version in wanted:
        if not version:
            print(f"Advisories for {key}: no version to ask about")
            verdicts.add(UNSURE)
            continue
        verdicts.add(report_advisories(key, version, facts_of(project, config, key), config))
    return worst(verdicts)


def stale(options):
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
        findings += [f"{key}: reminder of {day}: {text}" for day, text in sorted(decision.get("remind", {}).items())
                     if parse_day(day) <= today()]
        findings += [f"{key}: {name} was accepted until {terms['until']}: {terms['reason']}"
                     for name, terms in decision.get("accepted", {}).items() if expired(terms)]
        if decision.get("status") == "proposed" and (today() - decision["date"]).days > config["proposed_days"]:
            findings.append(f"{key}: proposed {decision['date']}, still waiting for a yes or a no")
    print("\n".join(findings) or "Nothing is stale")
    return NO if findings else OK


# --- Commands that change a package

def add(options):
    """Starts a decision as proposed, and a facts entry unless a source has one."""
    key, version = parse_release(options.package)
    project = find_project()
    path = entry(project / "decisions", key)
    if path.exists():
        raise DepbookError(f"{path} exists. Change it with set, approve, reject, accept, remind or early")
    write_entry(path, {"versions": options.versions or [version], "scope": options.scope, "status": "proposed",
                       "date": today()},
                (options.why or "TODO: why we use it, why these versions, how its advisories reach us. The ticket.") + "\n")
    print(f"wrote {path}")
    whose, facts = find_facts(project, load_config(project), key)
    if facts:
        print(f"Facts: already known, from {whose}. sync copies them here")
        return OK
    # No checked date: stale lists it until someone has looked the facts up
    copy = entry(project / "book", key)
    write_entry(copy, {"repository": "", "registry": "", "feeds": [], "publisher": "", "license": "",
                       "reviewed": version},
                "TODO: public facts only: age, maintainers, downloads, what it pulls in, provenance, advisories.\n")
    print(f"wrote {copy}")
    return OK


def change_decision(package, change, text=""):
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


def approve(options):
    versions = {"versions": options.versions} if options.versions else {}
    return change_decision(options.package, lambda decision: decision.update(
        versions, status="approved", date=today()), options.why)


def reject(options):
    return change_decision(options.package, lambda decision: decision.update(status="rejected", date=today()),
                           f"**Rejected {today()}:** {options.why}")


def accept(options):
    def change(decision):
        table = decision.setdefault("accepted", {})
        if options.drop:
            drop(table, options.advisory)
            return
        if not options.reason:
            raise DepbookError("Say why it doesn't count for us")
        until = {"until": parse_day(options.until)} if options.until else {}
        table[options.advisory] = until | {"reason": options.reason}
    return change_decision(options.package, change)


def remind(options):
    day = str(parse_day(options.day))

    def change(decision):
        table = decision.setdefault("remind", {})
        if options.drop:
            drop(table, day)
            return
        if not options.text:
            raise DepbookError("Remind of what?")
        table[day] = f"{table[day]}; {options.text}" if day in table else options.text
    return change_decision(options.package, change)


def early(options):
    _, version = parse_release(options.package)

    def change(decision):
        table = decision.setdefault("early", {})
        if options.drop:
            drop(table, version)
            return
        if not options.reason:
            raise DepbookError("Say why it can't wait")
        table[version] = options.reason
    return change_decision(options.package, change)


def drop(table, name):
    if name not in table:
        raise DepbookError(f"{name} isn't there. There are: {', '.join(table) or 'none'}")
    del table[name]


def set_fields(options):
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


def remove(options):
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

def sync(options):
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
        found = [(checked_on(entry(folder, key)), name, read(entry(folder, key))) for name, folder in others
                 if entry(folder, key).exists()]
        newest = max(found, default=None, key=lambda each: each[0])
        if newest and action != "CONFLICT" and newest[2] != result:
            if result is None:
                action, result, whose = "copy", newest[2], newest[1]
            elif newest[0] > (checked_on(here) if result == ours else checked_on(there)):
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
        print(f"{conflicts} changed here and there, or removed from the shared facts. Use take, or merge theirs into "
              "ours and: set <package> checked=today. To drop one: remove")
        return NO
    return OK


def checked_on(path):
    return header(path).get("checked") or datetime.date.min


def take(options):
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


def read_state(project):
    """What each entry was at its last sync, so we can tell which side changed since."""
    path = project / "sync.json"
    return json.loads(read(path)) if path.exists() else {}


def write_state(project, state):
    write(project / "sync.json", json.dumps(state, indent=2, sort_keys=True) + "\n")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def direction(ours, theirs, last):
    if ours is None:
        return "pull"
    if theirs is None:
        return "CONFLICT" if last else "push"
    if digest(ours) == last:
        return "pull"
    if digest(theirs) == last:
        return "push"
    return "CONFLICT"


def repos(options):
    project = find_project(required=False)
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


def describe(name, folder, readable):
    settings = load_config(folder)
    group = folder.name if name.startswith("shared ") else settings["group"]
    return (f"{name}: {folder}, group {group or 'NOT SET'}"
            f"{', public' if settings['public'] else ''}, {len(keys(folder / 'book'))} packages"
            f"{', read here' if name in readable else ''}")


def repos_add(options):
    folder = Path(options.folder).resolve()
    if not (folder / ".depbook").is_dir():
        raise DepbookError(f"{folder} has no .depbook folder: install depbook there first")
    known = load_repos()
    if known.get(folder.name, folder) != folder:
        raise DepbookError(f"{known[folder.name]} is already watched as {folder.name}")
    save_repos(known | {folder.name: folder})
    return repos(options)


def repos_remove(options):
    known = load_repos()
    drop(known, options.name)
    save_repos(known)
    print(f"No longer watching {options.name}. Its files stay")
    return OK


def share(options):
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

def config_command(options):
    project = find_project()
    if options.values:
        own = own_config(project) | parse_values(options.values, CONFIG)
        write(project / "config.toml", dump_toml(own))
    print(dump_toml(load_config(project)), end="")
    return OK


def install(options):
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


def update(options):
    """Replaces this project's copy of the tool with GitHub's, or with a clone's. Nothing downloaded is run."""
    project = find_project()
    if options.clone:
        files, source = tool_in(Path(options.clone)), options.clone
    else:
        files, source = tool_on_github(load_config(project)["update_from"], options.ref)
    print(f"depbook from {source}")
    copy_tool(files, project.parent / TOOL_FOLDER)
    return OK


def tool_in(folder):
    missing = [name for name in TOOL if not (folder / name).is_file()]
    if missing:
        raise DepbookError(f"Not a copy of depbook: {folder} has no {', '.join(missing)}")
    return {name: read(folder / name) for name in TOOL}


def tool_on_github(repository, ref):
    """Every file at one commit, so a push in between can't mix two versions."""
    base = f"{GITHUB_API}repos/{repository}"
    try:
        commit = fetch(f"{base}/commits/{urllib.parse.quote(ref, safe='')}")[0]["sha"]
        files = {name: fetch(f"{base}/contents/{name}?ref={commit}")[0]["content"] for name in TOOL}
    except (OSError, ValueError) as error:
        raise DepbookError(f"github.com/{repository} at {ref}: {error}. A private one needs GITHUB_TOKEN") from error
    decoded = {name: base64.b64decode(content).decode().replace("\r\n", "\n") for name, content in files.items()}
    return decoded, f"https://github.com/{repository}/tree/{commit}"


def copy_tool(files, folder):
    changed = [name for name, text in files.items() if not (folder / name).exists() or read(folder / name) != text]
    for name in changed:
        write(folder / name, files[name])
        print(f"wrote {folder / name}")
    print("Review the diff before you commit it" if changed else "Already up to date")


# --- The command line

def build_parser():
    parser = argparse.ArgumentParser(prog="depbook", description="Dependency facts and decisions, one file per package")
    commands = parser.add_subparsers(required=True, metavar="command")

    def command(name, run, text, *positional, group=commands):
        added = group.add_parser(name, help=text, description=text)
        added.set_defaults(run=run)
        for argument in positional:
            added.add_argument(argument)
        return added

    command("show", show, "print one package's decision and facts", "package")
    command("list", list_entries, "one line per package").add_argument(
        "text", nargs="?", default="", help="only lines containing this")
    command("check", check, "is this version approved, old enough and free of advisories", "package")
    command("advisories", advisories, "ask OSV and the projects' own feeds").add_argument(
        "packages", nargs="*", help="npm:vite@7.3.8 ... (default: every reviewed version in the project)")
    command("stale", stale, "due reminders, old facts, waiting proposals, expired acceptances")

    adding = command("add", add, "start a proposed decision and its facts", "package")
    adding.add_argument("--scope", choices=["build", "tool", "temporary"], default="build")
    approving = command("approve", approve, "record the user's yes", "package")
    for each in (adding, approving):
        each.add_argument("--versions", action="append", help="a range, repeatable (default for add: that version)")
        each.add_argument("--why", help="text for the decision")
    command("reject", reject, "record the user's no", "package", "why")
    accepting = command("accept", accept, "an advisory that doesn't count for us", "package", "advisory")
    accepting.add_argument("reason", nargs="?")
    accepting.add_argument("--until", help="YYYY-MM-DD, from when it counts again")
    reminding = command("remind", remind, "a note stale shows from that day on", "package", "day")
    reminding.add_argument("text", nargs="?")
    hurrying = command("early", early, "let one version skip the waiting time", "package")
    hurrying.add_argument("reason", nargs="?")
    for each in (accepting, reminding, hurrying):
        each.add_argument("--drop", action="store_true", help="take it back")
    command("set", set_fields, f"change fields: {', '.join(FACT_FIELDS | DECISION_FIELDS)}", "package").add_argument(
        "values", nargs="+", metavar="name=value")
    command("remove", remove, "forget a package in this project; others keep their facts", "package")

    command("sync", sync, "exchange facts, never decisions").add_argument(
        "--dry-run", action="store_true", help="only say what would be copied")
    command("take", take, "replace our facts with one source's", "package", "source")
    watched = command("repos", repos, "the projects and shared facts this machine knows").add_subparsers(metavar="action")
    command("add", repos_add, "watch a project for newer facts", "folder", group=watched)
    command("remove", repos_remove, "stop watching one; its files stay", "name", group=watched)
    command("share", share, "keep a group's shared facts in the home folder", "group").add_argument(
        "--public", action="store_true", help="let other groups take them")

    command("config", config_command, "show or change the project's settings").add_argument(
        "values", nargs="*", metavar="name=value")
    command("install", install, "copy depbook into a project", "project").add_argument(
        "--group", help="the project's group, such as work or personal")
    updating = command("update", update, "bring this project's copy of depbook up to date from GitHub")
    updating.add_argument("--ref", default="main", help="a branch, tag or commit (default: main)")
    updating.add_argument("--clone", help="read this local clone instead of GitHub")
    return parser


def main(arguments=None):
    options = build_parser().parse_args(arguments)
    try:
        return options.run(options)
    except DepbookError as error:
        print(error, file=sys.stderr)
        return UNSURE


def run():
    """The depbook command of the PyPI package."""
    sys.stdout.reconfigure(encoding="utf-8")  # Windows pipes default to the ANSI code page
    return main()


if __name__ == "__main__":
    sys.exit(run())
