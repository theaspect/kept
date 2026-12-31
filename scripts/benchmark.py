"""How fast kept reads its archive: the pages and searches a user waits for, timed on a copy of a real data folder.

    python scripts/benchmark.py [--data FOLDER] [--runs N] [--analyze] [--keep]

The archive and its derived results (the search index by meaning) are copied into a temporary folder (SQLite's
backup: consistent while kept runs); the media file is linked, never written. Reads go as serve's do (D166): pooled
connections, the files mapped into memory as Settings say. Each operation runs N times after a first, cold one: the
first, the median and the slowest are reported. With --analyze, SQLite's statistics are gathered on the copy as kept
would (`PRAGMA optimize`, archive.optimize) and every operation is timed again, with each query whose plan changed.
The copy is deleted at the end (--keep keeps it). Nothing in the data folder is written: its settings and models are
read, nothing else.
"""

import argparse
import os
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def copy_data(data: Path, into: Path) -> None:
    """The archive and derived.sqlite copied (backup API), media.sqlite linked (read only), as a data folder lays
    them out (its levels, D254; a data folder kept has not opened since still read in its old layout)."""
    old = not (data / "crucial").is_dir()
    for level in ("crucial", "media", "costly", "rebuildable"):
        (into / level).mkdir(parents=True)
    for source, target in (
        (data / ("backup" if old else "crucial") / "archive.sqlite", into / "crucial" / "archive.sqlite"),
        (data / "rebuildable" / "derived.sqlite", into / "rebuildable" / "derived.sqlite"),
        (data / "costly" / "projections.sqlite", into / "costly" / "projections.sqlite"),
    ):
        if not source.exists():
            continue
        started = time.perf_counter()
        src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
        dst = sqlite3.connect(target)
        src.backup(dst)
        src.close()
        dst.close()
        print(f"copied {source.name}: {source.stat().st_size / 1e9:.1f} GB in {time.perf_counter() - started:.0f} s")
    media = data / ("backup" if old else "media") / "media.sqlite"
    if media.exists():
        try:
            os.link(media, into / "media" / "media.sqlite")
        except OSError:
            shutil.copyfile(media, into / "media" / "media.sqlite")


def operations(a) -> list[tuple[str, object]]:
    """(name, function of a reader) for what a user waits for, on this archive's two biggest chats."""
    from kept.core import settings
    from kept.steps import vectors
    from kept.store import duplicates, tags
    from kept.viewer import viewer

    big = [r[0] for r in a.db.execute("SELECT chat_id FROM messages GROUP BY chat_id ORDER BY count(*) DESC LIMIT 2")]
    found: list[tuple[str, object]] = [
        ("home page", lambda a: viewer.home_data(a)),
        ("all chats", lambda a: viewer.all_chats_data(a)),
        ("status numbers", lambda a: viewer.status_json(a)),
        ("timeline: newest page", lambda a: viewer.timeline_list(a, {})),
    ]
    year_back = a.db.execute(
        "SELECT place, chat_id, message_id FROM messages ORDER BY place DESC LIMIT 1 "
        "OFFSET (SELECT count(*) / 4 FROM messages)"
    ).fetchone()
    if year_back:
        cursor = f"{year_back[0]}_{year_back[1]}_{year_back[2]}"
        found.append(("timeline: a page further back", lambda a: viewer.timeline_list(a, {"before": cursor})))
    for n, chat in enumerate(big, 1):
        count = a.db.execute("SELECT count(*) FROM messages WHERE chat_id = ?", (chat,)).fetchone()[0]
        middle = a.db.execute(
            "SELECT message_id FROM messages WHERE chat_id = ? ORDER BY place, message_id LIMIT 1 OFFSET ?",
            (chat, count // 2),
        ).fetchone()[0]
        name = f"chat {n} ({count:,} messages)"
        found += [
            (f"{name}: its page (HTML)", lambda a, c=chat: viewer.chat(a, c, {})),
            (f"{name}: newest page", lambda a, c=chat: viewer.chat_list(a, c, {})),
            (f"{name}: a page in the middle", lambda a, c=chat, m=middle: viewer.chat_list(a, c, {"before": str(m)})),
            (f"{name}: date rail", lambda a, c=chat: viewer.rail_view(a, c, "", [], {})),
            (f"{name}: tag counts, made", lambda a, c=chat: tags.counts(a.db, c, [])),
            (f"{name}: each message's tags, made", lambda a, c=chat: tags.of_messages(a.db, c)),
            (f"{name}: duplicates scan, made", lambda a, c=chat: duplicates.scan(a.db, c)),
        ]
    rules = settings.load()
    found += [
        ("search: a word (and by meaning)", lambda a: viewer.search_data(a, {"q": "video"})),
        ("search: a filter", lambda a: viewer.search_data(a, {"q": "has:video"})),
        ("search: by meaning alone", lambda a: vectors.by_meaning(a.db, rules, "video", limit=100)),
        ("search: words, newest first", lambda a: viewer.search_data(a, {"q": "video", "sort": "newest"})),
    ]
    return found


def measure(ops, runs: int, statements: set[str] | None = None) -> dict[str, tuple[float, float, float]]:
    """name -> (first, median, slowest) in ms; each run on a pooled reader, as serve's requests. `statements`
    collects the SQL run (for the plans)."""
    from kept.store import archive
    from kept.viewer import viewer

    found = {}
    for name, fn in ops:
        times = []
        for _ in range(runs + 1):
            a = viewer.Archive(archive.path())
            if statements is not None:
                a.db.set_trace_callback(statements.add)
            started = time.perf_counter()
            try:
                fn(a)
            except Exception as e:  # an operation this archive cannot do (no search index by meaning, say)
                print(f"  {name}: {type(e).__name__}: {e}")
                times = []
                break
            finally:
                a.db.set_trace_callback(None)
                a.close()
            times.append((time.perf_counter() - started) * 1000)
        if times:
            found[name] = (times[0], statistics.median(times[1:]), max(times[1:]))
            print(f"  {name}: first {times[0]:.0f} ms, median {found[name][1]:.1f} ms", flush=True)
    return found


def timings(ops, runs: int) -> dict[str, list[float]]:
    """name -> the times in ms of `runs` runs, after one to warm up."""
    from kept.store import archive
    from kept.viewer import viewer

    found: dict[str, list[float]] = {}
    for name, fn in ops:
        times = []
        for _ in range(runs + 1):
            a = viewer.Archive(archive.path())
            started = time.perf_counter()
            try:
                fn(a)
            except Exception:  # said by the first timing already
                times = []
                break
            finally:
                a.close()
            times.append((time.perf_counter() - started) * 1000)
        if times:
            found[name] = times[1:]
    return found


def _writer(work: Path) -> sqlite3.Connection:
    """The copies only, writable: media.sqlite is linked to the data folder's own and stays untouched."""
    db = sqlite3.connect(work / "crucial" / "archive.sqlite")
    db.execute("ATTACH DATABASE ? AS derived", (str(work / "rebuildable" / "derived.sqlite"),))
    db.execute("ATTACH DATABASE ? AS costly", (str(work / "costly" / "projections.sqlite"),))
    return db


def _with_statistics(db: sqlite3.Connection) -> list[str]:
    """The copies' databases that have statistics (kept gathers the archive's: archive.optimize)."""
    return [
        schema
        for schema in ("main", "derived")
        if db.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE name = 'sqlite_stat1'").fetchone()
    ]


def gather_statistics(work: Path) -> dict[str, list[tuple]]:
    """SQLite's statistics gathered on the copy as kept does (archive.optimize); returned, to switch them off and on."""
    from kept.store import archive, reader

    reader.close_all()
    started = time.perf_counter()
    db = _writer(work)
    archive.optimize(db)
    db.commit()
    saved = {
        schema: db.execute(f"SELECT tbl, idx, stat FROM {schema}.sqlite_stat1").fetchall()
        for schema in _with_statistics(db)
    }
    db.close()
    print(
        f"statistics gathered in {time.perf_counter() - started:.1f} s "
        f"({sum(len(rows) for rows in saved.values())} indexes)"
    )
    return saved


def use_statistics(work: Path, saved: dict[str, list[tuple]] | None) -> None:
    """The statistics in force on the copy: `saved`, or none; connections opened after read them."""
    from kept.store import reader

    reader.close_all()
    db = _writer(work)
    for schema in _with_statistics(db):
        db.execute(f"DELETE FROM {schema}.sqlite_stat1")
        if saved and schema in saved:
            db.executemany(f"INSERT INTO {schema}.sqlite_stat1 (tbl, idx, stat) VALUES (?, ?, ?)", saved[schema])
    db.commit()
    db.close()


def plans(statements: set[str]) -> dict[str, str]:
    """Each statement's query plan, on a fresh reader (statements that are not reads are left out)."""
    from kept.store import archive
    from kept.viewer import viewer

    a = viewer.Archive(archive.path())
    found = {}
    try:
        for sql in statements:
            if not sql.lstrip().upper().startswith(("SELECT", "WITH")):
                continue
            try:
                found[sql] = " | ".join(r[3] for r in a.db.execute("EXPLAIN QUERY PLAN " + sql))
            except sqlite3.Error:
                continue
    finally:
        a.close()
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, help="the data folder (default: kept's own, as config finds it)")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--analyze", action="store_true", help="also time it with SQLite's statistics gathered")
    parser.add_argument("--rounds", type=int, default=3, help="with --analyze: rounds without and with, in turn")
    parser.add_argument("--keep", action="store_true", help="keep the copy (its folder is printed)")
    given = parser.parse_args()
    from kept.core import config

    if given.data:
        config.DATA_DIR = given.data
    config.use_environment(True)
    data = config.OUTPUT_DIR
    work = Path(tempfile.mkdtemp(prefix="kept-benchmark-"))
    print(f"data: {data}\ncopy: {work}")
    try:
        copy_data(data, work)
        config.OUTPUT_DIR = work  # reading the copy; settings and models stay the data folder's (DATA_DIR)
        from kept.store import archive

        copied = sqlite3.connect(archive.path())
        schema = copied.execute("PRAGMA user_version").fetchone()[0]
        copied.close()
        if schema != archive.SCHEMA_VERSION:
            print(
                f"the archive is at schema {schema}, this code reads {archive.SCHEMA_VERSION}: benchmark a data "
                f"folder this build has upgraded (kept upgrade), or pass --data"
            )
            return 1
        from kept.store import reader

        reader.POOLED = True
        first = _reader()
        ops = operations(first)
        first.close()
        print("timing (no statistics)" if given.analyze else "timing")
        seen: set[str] = set()
        measure(ops, given.runs, seen)
        if not given.analyze:
            return 0
        plans_before = plans(seen)
        saved = gather_statistics(work)
        plans_after = plans(set(plans_before))
        # Without and with statistics in turn, `rounds` times: a busy stretch of the machine (kept's own background
        # work) then falls on both alike; each round starts with fresh connections, which read the statistics anew
        found: dict[bool, dict[str, list[float]]] = {False: {}, True: {}}
        for round_no in range(1, given.rounds + 1):
            for on in (False, True):
                use_statistics(work, saved if on else None)
                print(f"round {round_no}, {'with' if on else 'without'} statistics", flush=True)
                for name, times in timings(ops, given.runs).items():
                    found[on].setdefault(name, []).extend(times)
        print(
            f"\n{'operation (median of ' + str(given.rounds * given.runs) + ' runs each)':<52} {'without':>10} "
            f"{'with':>10}"
        )
        for name, without in found[False].items():
            if name in found[True]:
                b, a_ = statistics.median(without), statistics.median(found[True][name])
                mark = "  faster" if a_ < b * 0.85 else "  SLOWER" if a_ > b * 1.15 else ""
                print(f"{name:<52} {b:>8.1f}ms {a_:>8.1f}ms{mark}")
        changed = [sql for sql in plans_before if plans_after.get(sql) != plans_before[sql]]
        print(f"\nquery plans changed: {len(changed)} of {len(plans_before)} statements; by shape (literals as ?):")
        shapes: dict[tuple[str, str, str], int] = {}
        for sql in changed:
            key = (_shape(sql), _shape(plans_before[sql]), _shape(plans_after.get(sql, "?")))
            shapes[key] = shapes.get(key, 0) + 1
        for (sql, was, now), n in sorted(shapes.items(), key=lambda kv: -kv[1]):
            print(f"- {n} x {sql[:150]}\n    without: {was[:220]}\n    with:    {now[:220]}")
        return 0
    finally:
        from kept.store import reader

        reader.close_all()
        if given.keep:
            print(f"kept: {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)


def _shape(text: str) -> str:
    """A statement or plan with its literals as ? (one line): the same query asked of other messages reads as one."""
    import re

    one_line = " ".join(text.split())
    return re.sub(r"\?(, ?\?)+", "?", re.sub(r"'[^']*'|-?\b\d+\b", "?", one_line))


def _reader():
    from kept.store import archive
    from kept.viewer import viewer

    return viewer.Archive(archive.path())


if __name__ == "__main__":
    sys.exit(main())
