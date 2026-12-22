"""Find the user's private Telegram content in this repository: the privacy check before a commit (scripts/hooks).

The repository is public, the archive is not (.claude/CLAUDE.md, Secrets). The terms come from the archive itself,
read at each scan and never written anywhere: chat titles, people's names and @usernames, the t.me and X handles and
the URLs of the links it kept, and the messages' own words (any run of PHRASE_WORDS words a message holds, through
the word index). A hit is a leak until judged otherwise: a generic word that is also a chat's title, an open-source
project's URL the user also read about. A verdict goes to the git-ignored .private/decisions.tsv, so the next scan
shows only what is new.

Standard library only. Run from the repository (the default) or name it with --repo.

    python -I scripts/privacy_scan.py scan [--staged | --history | --message FILE]
    python -I scripts/privacy_scan.py decide --term T [--term T2] --reason "..." [--where GLOB] [--leak]

The archives read: the installed kept's (%LOCALAPPDATA%\\kept) and the source tree's (dev-data), those present.
Extra terms the archive does not hold (a search the user typed, say): one per line in .private/extra.terms.
"""

import argparse
import collections
import datetime
import fnmatch
import functools
import io
import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PRIVATE = REPO / ".private"
PHRASE_WORDS = 8  # a run this long, word for word in a message, is a quote of it (6 matched common English)
SHORTEST = 4  # a one-word term shorter than this would match everywhere
WORD = re.compile(r"\w+")
URL = re.compile(r"(?:\w+://)?(?:www\.|mobile\.|m\.)?((?:[a-z0-9-]+\.)+[a-z]{2,}/[^\s\"'<>()\[\]`|]+)", re.I)
HANDLE_HOSTS = {"t.me", "telegram.me", "x.com", "twitter.com"}
NOT_HANDLES = {
    "c",
    "s",
    "i",
    "share",
    "joinchat",
    "addstickers",
    "proxy",
    "home",
    "search",
    "intent",
    "hashtag",
    "settings",
    "explore",
    "status",
    "messages",
    "notifications",
    "privacy",
    "tos",
}
SKIPPED = ("third_party/", ".private/")


def data_folders() -> list[Path]:
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "kept"
    return [f for f in (local, REPO / "dev-data") if (f / "backup" / "archive.sqlite").is_file()]


def read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def words(text: str) -> list[str]:
    return WORD.findall(text.casefold())


def handle_of(url: str) -> str:
    """The account or channel a t.me or X address names, or ''."""
    host, _, path = url.casefold().partition("/")
    name = path.split("/")[0].split("?")[0]
    if host not in HANDLE_HOSTS or name in NOT_HANDLES or len(name) < SHORTEST or name.startswith("+"):
        return ""
    return name


class Terms:
    """Every private term, by kind (names of several words also by their first word), and the word index."""

    def __init__(self, folders: list[Path]) -> None:
        self.kinds: dict[str, str] = {}  # term (its words joined by a space) -> kind
        self.indexes: list[sqlite3.Connection] = []
        for folder in folders:
            self._read(folder)
        extra = PRIVATE / "extra.terms"
        if extra.is_file():
            for line in extra.read_text(encoding="utf-8").splitlines():
                self._add(line, "extra term")
        self.by_first: dict[str, list[list[str]]] = collections.defaultdict(list)  # names of several words
        for term in self.kinds:
            if " " in term and not term.startswith("url "):
                self.by_first[term.split()[0]].append(term.split())
        self.quoted: dict[str, bool] = {}
        self.committed: Callable[[], set[int]] | None = None  # runs the repository holds already (the hook's)

    def close(self) -> None:
        for db in self.indexes:
            db.close()

    def _add(self, text: str, kind: str) -> None:
        term = " ".join(words(text))
        if len(term) >= SHORTEST and not term.isdigit():
            self.kinds.setdefault(term, kind)

    def _read(self, folder: Path) -> None:
        db = read_only(folder / "backup" / "archive.sqlite")
        try:
            for (title,) in db.execute("SELECT title FROM chats"):
                self._add(title, "chat title")
            for first, last, username in db.execute("SELECT first_name, last_name, username FROM users"):
                self._add(f"{first} {last}", "person's name")
                if len(last) > SHORTEST:
                    self._add(last, "person's last name")
                self._add(username, "person's @username")
            for (url,) in db.execute("SELECT DISTINCT url FROM link_captures"):
                bare = re.sub(r"^\w+://(?:www\.|mobile\.|m\.)?", "", url).rstrip("/")
                handle = handle_of(bare)
                if handle:
                    self._add(handle, "t.me or X handle")
                self.kinds.setdefault("url " + bare.casefold(), "kept link")
        finally:
            db.close()
        derived = folder / "rebuildable" / "derived.sqlite"
        if derived.is_file():
            self.indexes.append(read_only(derived))

    def found(self, line: str) -> list[tuple[str, str]]:
        """(term, kind) of each private term in one line of text."""
        hits = {}
        tokens = words(line)
        for at, token in enumerate(tokens):
            if token in self.kinds:
                hits[token] = self.kinds[token]
            for name in self.by_first.get(token, ()):
                if tokens[at : at + len(name)] == name:
                    hits[" ".join(name)] = self.kinds[" ".join(name)]
        for m in URL.finditer(line):
            bare = m.group(1).rstrip("/.").casefold()
            if "url " + bare in self.kinds:
                hits[bare] = "kept link"
            handle = handle_of(bare)
            if handle in self.kinds:
                hits[handle] = self.kinds[handle]
        for start, end in self._quoted_spans(tokens):
            hits[" ".join(tokens[start:end])] = "words of a message"
        return list(hits.items())

    def _quoted_spans(self, tokens: list[str]) -> list[tuple[int, int]]:
        """[start, end) of each stretch of the line a message holds word for word, overlapping runs joined."""
        runs = {at: " ".join(tokens[at : at + PHRASE_WORDS]) for at in range(len(tokens) - PHRASE_WORDS + 1)}
        runs = {at: r for at, r in runs.items() if sum(w.isdigit() for w in r.split()) < 2}
        if not runs or not self._in_a_message(list(dict.fromkeys(runs.values()))):  # the line once, then which (rare)
            return []
        old = self.committed() if self.committed else set()
        spans: list[tuple[int, int]] = []
        for at, run in runs.items():
            if hash(run) in old or not self._in_a_message([run]):
                continue
            if spans and at < spans[-1][1]:
                spans[-1] = (spans[-1][0], at + PHRASE_WORDS)
            else:
                spans.append((at, at + PHRASE_WORDS))
        return spans

    def _in_a_message(self, runs: list[str]) -> bool:
        """Whether any message holds one of the runs of words, as written (one look at the word index for all)."""
        query = " OR ".join(f'"{r}"' for r in runs)
        if query not in self.quoted:
            self.quoted[query] = any(
                db.execute("SELECT 1 FROM message_search WHERE message_search MATCH ? LIMIT 1", (query,)).fetchone()
                for db in self.indexes
            )
        return self.quoted[query]


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, check=True).stdout.decode(
        "utf-8", "replace"
    )


def blobs(paths: dict[str, str]) -> Iterator[tuple[str, str, str]]:
    """(path, sha, text) of each text blob of {sha: path}."""
    cat = subprocess.Popen(
        ["git", "-C", str(REPO), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    assert cat.stdin and cat.stdout
    for sha, path in paths.items():
        cat.stdin.write(sha.encode() + b"\n")
        cat.stdin.flush()
        header = cat.stdout.readline().split()
        data = cat.stdout.read(int(header[2])) if len(header) == 3 else b""
        cat.stdout.read(1)
        if header[1:2] == [b"blob"] and b"\0" not in data[:8000]:
            yield path, sha, data.decode("utf-8", "replace")
    cat.stdin.close()
    cat.wait()


def committed_runs() -> set[int]:
    """Every run of PHRASE_WORDS words in the last commit's files: staged text the repository holds already (moved,
    re-wrapped) is not a new quote, though a message holds it too (one of kept's own texts the user posted)."""
    paths = {}
    for line in git("ls-tree", "-r", "HEAD").splitlines():
        meta, _, path = line.partition("\t")
        if meta.split()[1] == "blob" and not path.startswith(SKIPPED):
            paths[meta.split()[2]] = path
    runs = set()
    for _, _, text in blobs(paths):
        for line in text.splitlines():
            tokens = words(line)
            runs.update(hash(" ".join(tokens[at : at + PHRASE_WORDS])) for at in range(len(tokens) - PHRASE_WORDS + 1))
    return runs


def staged() -> Iterator[tuple[str, str]]:
    """(where, line): each line the staged changes add."""
    path = None
    for line in git("diff", "--cached", "-U0", "--no-color", "--no-ext-diff").splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("+") and path and not path.startswith(SKIPPED):
            yield path, line[1:]


def message(file: str) -> Iterator[tuple[str, str]]:
    for line in Path(file).read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("# ------------------------ >8"):
            break  # git commit -v: the diff below is not the message
        if not line.startswith("#"):
            yield "the commit message", line


def history() -> Iterator[tuple[str, str]]:
    """(where, line): each line of each version of each file, every path, every commit message and author."""
    paths = {}
    for line in git("rev-list", "--all", "--objects").splitlines():
        sha, _, path = line.partition(" ")
        if path and not path.startswith(SKIPPED):
            paths.setdefault(sha, path)
    for path in sorted(set(paths.values())):
        yield "a path", path
    seen = set()
    for path, sha, text in blobs(paths):
        for line in text.splitlines():
            if line not in seen:  # a line kept from version to version is scanned once, where it first came
                seen.add(line)
                yield f"{path} ({sha[:10]})", line
    for entry in git("log", "--all", "--format=%x02%h%x01%an <%ae> %cn <%ce>%x01%B").split("\x02")[1:]:
        sha, people, body = entry.split("\x01", 2)
        yield f"commit {sha}", people
        for line in body.splitlines():
            yield f"commit {sha}", line


def tree() -> Iterator[tuple[str, str]]:
    for path in git("ls-files").splitlines():
        if path.startswith(SKIPPED):
            continue
        yield "a path", path
        try:
            data = (REPO / path).read_bytes()
        except OSError:
            continue
        if b"\0" not in data[:8000]:
            for line in data.decode("utf-8", "replace").splitlines():
                yield path, line


def read_decisions() -> list[dict[str, str]]:
    file = PRIVATE / "decisions.tsv"
    if not file.is_file():
        return []
    rows = file.read_text(encoding="utf-8").splitlines()
    header = rows[0].split("\t")
    return [dict(zip(header, r.split("\t"), strict=False)) for r in rows[1:] if r.strip()]


def allowed(decisions: list[dict[str, str]], term: str, where: str) -> bool:
    """True when the latest verdict on the term, for this place, says it is not a leak."""
    verdict = None
    for d in decisions:
        if d["term"] == term and fnmatch.fnmatch(where, d.get("where") or "*"):
            verdict = d["verdict"]
    return verdict == "not a leak"


def scan(a: argparse.Namespace) -> int:
    folders = data_folders()
    if not folders:
        print(
            "privacy scan: no kept archive on this PC (%LOCALAPPDATA%\\kept, dev-data): nothing to compare with",
            file=sys.stderr,
        )
        return 0
    terms = Terms(folders)
    if a.staged or a.message:  # the hook: only what is new to the repository, read once if a run needs it
        terms.committed = functools.cache(committed_runs)
    lines = staged() if a.staged else history() if a.history else message(a.message) if a.message else tree()
    decisions = read_decisions()
    hits: dict[tuple[str, str], list[tuple[str, str]]] = collections.defaultdict(list)
    try:
        for where, line in lines:
            for term, kind in terms.found(line):
                if not allowed(decisions, term, where.split(" (")[0]):
                    hits[(term, kind)].append((where, line.strip()))
    finally:
        terms.close()
    if not hits:
        return 0
    print(f"privacy scan: {len(hits)} private terms of the archive (read in {', '.join(map(str, folders))}):")
    for (term, kind), places in sorted(hits.items(), key=lambda kv: -len(kv[1])):
        print(f"\n  {term!r} ({kind}), {len(places)} lines:")
        for where, line in places[: a.shown]:
            print(f"    {where}: {line[:160]}")
    print('\nFix each leak; or, for a term that is not one: privacy_scan.py decide --term T --reason "..."')
    return 1


def decide(a: argparse.Namespace) -> int:
    file = PRIVATE / "decisions.tsv"
    PRIVATE.mkdir(exist_ok=True)
    new = not file.is_file()
    with file.open("a", encoding="utf-8", newline="\n") as f:
        if new:
            f.write("term\twhere\tverdict\treason\tdate\n")
        for term in a.term:
            verdict = "leak" if a.leak else "not a leak"
            f.write(
                "\t".join(
                    (
                        " ".join(words(term)) if " " in term else term.casefold(),
                        a.where,
                        verdict,
                        a.reason.replace("\t", " "),
                        str(datetime.date.today()),
                    )
                )
                + "\n"
            )
    print(f"{len(a.term)} verdicts in {file}")
    return 0


def main() -> int:
    for stream in (sys.stdout, sys.stderr):  # UTF-8 whatever the console: the names are in any script
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="look for the archive's private terms (default: the files as they are)")
    which = s.add_mutually_exclusive_group()
    which.add_argument("--staged", action="store_true", help="the lines the staged changes add")
    which.add_argument("--history", action="store_true", help="every version of every file, every commit message")
    which.add_argument("--message", help="a commit message's file (the commit-msg hook)")
    s.add_argument("--shown", type=int, default=3, help="lines shown per term")
    d = sub.add_parser("decide", help="record a verdict on a term")
    d.add_argument("--term", required=True, action="append", help="repeat for several")
    d.add_argument("--reason", required=True)
    d.add_argument("--where", default="*", help="a path glob the verdict covers (default: everywhere)")
    d.add_argument("--leak", action="store_true", help="a leak still to fix (the default: not a leak)")
    a = p.parse_args()
    return scan(a) if a.cmd == "scan" else decide(a)


if __name__ == "__main__":
    sys.exit(main())
