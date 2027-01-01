"""People (D144): the faces found in the stored pictures, grouped into people, with the user's word on them.

**What is kept where.** The faces, their fingerprints and the automatic groups are costly data (costly/people.sqlite,
45-TRANSLATION 5b.3: `faces`, `faces_read`, `faces_meta`), made again when lost, by days of the graphics card. The user's word is backed up (archive.sqlite):
`overlay_people` (a person's name, hidden, merged into another) and `overlay_face_people` (a face put with a person,
or taken out of every one), the latest row of each winning. A face is named by its picture and its place among the
picture's faces (left to right), so the user's word outlives that file.

**Who a face is.** A face the user placed is that person's. Every other face goes with its automatic group, and a
group is the person most of its placed faces belong to; a group with none placed is a person of its own, unnamed
("g" and the group's number), until the user names, hides or merges it: then each of its faces is placed, and the
group gets a lasting key ("p" and 12 hex digits). A merged person is the one it was merged into (followed to the
end).

**Grouping.** A new face joins the group whose average fingerprint is most alike, when at least `same_person` alike
(the cosine of the two), else starts one. A change of `same_person` groups every face again.
"""

import json
import logging
import math
import secrets
import sqlite3
import time
from array import array
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from operator import mul
from typing import TYPE_CHECKING, Any

from kept.core import units

if TYPE_CHECKING:
    from kept.core.settings import Settings
    from kept.extensions.people.faces import Engine, Face
    from kept.steps.pipeline import Done, Work

log = logging.getLogger("kept.people")

FILE = "people.sqlite"  # its own file in the costly level (registry.Tables.file): days of the graphics card
SCHEMA = """
CREATE TABLE IF NOT EXISTS people.faces (
        id          INTEGER PRIMARY KEY,
        sha256      TEXT NOT NULL,          -- the picture
        n           INTEGER NOT NULL,       -- its place among the picture's faces, left to right
        x REAL NOT NULL, y REAL NOT NULL, w REAL NOT NULL, h REAL NOT NULL,  -- the box: fractions of the picture
        points      TEXT NOT NULL,          -- JSON: the eyes, the nose tip, the mouth's corners (fractions)
        score       REAL NOT NULL,          -- how sure the detector is
        fingerprint BLOB NOT NULL,          -- SFace's 128 float32, of length one
        grp         INTEGER NOT NULL,       -- the automatic group
        UNIQUE (sha256, n)
    );

CREATE INDEX IF NOT EXISTS people.faces_by_group ON faces (grp);

CREATE TABLE IF NOT EXISTS people.faces_read (  -- each picture looked at, with no face or some
        sha256      TEXT PRIMARY KEY,
        version     TEXT NOT NULL,          -- the engine's: another finds the faces again
        width       INTEGER NOT NULL,       -- as decoded (its longer side at most 1280)
        height      INTEGER NOT NULL,
        faces       INTEGER NOT NULL,
        problem     TEXT NOT NULL DEFAULT '',  -- set: Windows could not decode it (not tried again)
        read_at     TEXT NOT NULL
    );

CREATE TABLE IF NOT EXISTS people.faces_meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

# Pictures whose faces are looked for: photos and preview pictures, not stickers, avatars or thumbnails (as OCR's)
PICTURES = (
    "SELECT DISTINCT f.sha256 FROM message_files f JOIN media m USING (sha256) WHERE f.status = 'stored' "
    "AND m.mime LIKE 'image/%' AND f.role NOT LIKE '%sticker%' AND f.role NOT LIKE '%thumbnail%' "
    "AND NOT EXISTS (SELECT 1 FROM faces_read r WHERE r.sha256 = f.sha256 AND r.version = ?)"
)


def ensure(db: sqlite3.Connection) -> None:
    """Its tables in its own file (made with a new file too: the manifest's schema)."""
    for statement in SCHEMA.split(";"):
        if statement.strip():
            db.execute(statement)


def counts(db: sqlite3.Connection) -> list[dict[str, Any]]:
    """For Statistics (D261): the faces found and the pictures looked at; none before faces were ever looked for."""
    if not made(db):
        return []
    faces, read = db.execute("SELECT (SELECT count(*) FROM faces), (SELECT count(*) FROM faces_read)").fetchone()
    return [{"title": "Faces", "by": f"{read:,} pictures looked at", "count": faces}]


def made(db: sqlite3.Connection) -> bool:
    """Whether its tables are there: faces were looked for at least once."""
    try:  # a reader attaches the file only when it exists
        return db.execute("SELECT 1 FROM people.sqlite_master WHERE name = 'faces'").fetchone() is not None
    except sqlite3.OperationalError:
        return False


def _vector(blob: bytes) -> array:
    found = array("f")
    found.frombytes(blob)
    return found


def alike(a: Iterable[float], b: Iterable[float]) -> float:
    return sum(map(mul, a, b))


def _unit(values: Sequence[float]) -> list[float]:
    length = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / length for v in values]


class Groups:
    """The automatic groups: each one's summed fingerprints, so a new face is compared with every group's average."""

    def __init__(self, threshold: float) -> None:
        self.threshold = threshold
        self.sums: dict[int, list[float]] = {}
        self.means: dict[int, list[float]] = {}

    @classmethod
    def load(cls, db: sqlite3.Connection, threshold: float) -> "Groups":
        groups = cls(threshold)
        for grp, blob in db.execute("SELECT grp, fingerprint FROM faces"):
            groups._add(grp, _vector(blob))
        groups.means = {g: _unit(s) for g, s in groups.sums.items()}
        return groups

    def _add(self, grp: int, vector: Sequence[float]) -> None:
        total = self.sums.get(grp)
        self.sums[grp] = list(vector) if total is None else [a + b for a, b in zip(total, vector, strict=True)]

    def place(self, vector: Sequence[float]) -> int:
        """The group a face joins (and adds to), or a new one."""
        best, best_alike = None, self.threshold
        for grp, mean in self.means.items():
            score = alike(mean, vector)
            if score >= best_alike:
                best, best_alike = grp, score
        if best is None:
            best = max(self.sums, default=0) + 1
        self._add(best, vector)
        self.means[best] = _unit(self.sums[best])
        return best


def regroup(db: sqlite3.Connection, threshold: float) -> int:
    """Every face grouped again, in picture order (the same faces give the same groups); returns how many groups."""
    groups = Groups(threshold)
    rows = db.execute("SELECT id, fingerprint FROM faces ORDER BY sha256, n").fetchall()
    placed = [(groups.place(_vector(blob)), face_id) for face_id, blob in rows]
    db.executemany("UPDATE faces SET grp = ? WHERE id = ?", placed)
    db.execute("INSERT OR REPLACE INTO faces_meta VALUES ('same_person', ?)", (repr(threshold),))
    return len(groups.sums)


def keep_faces(
    db: sqlite3.Connection,
    groups: Groups,
    sha256: str,
    version: str,
    width: int,
    height: int,
    found: "list[Face]",
    problem: str = "",
) -> None:
    """One picture's faces (faces.Face), left to right, each placed in a group; the picture marked as read."""
    db.execute("DELETE FROM faces WHERE sha256 = ?", (sha256,))
    for n, face in enumerate(sorted(found, key=lambda f: (f.box[0], f.box[1]))):
        grp = groups.place(_vector(face.fingerprint))
        db.execute(
            "INSERT INTO faces (sha256, n, x, y, w, h, points, score, fingerprint, grp) VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (sha256, n, *face.box, json.dumps([round(p, 5) for p in face.points]), face.score, face.fingerprint, grp),
        )
    db.execute(
        "INSERT OR REPLACE INTO faces_read (sha256, version, width, height, faces, problem, read_at) VALUES "
        "(?, ?, ?, ?, ?, ?, datetime('now'))",
        (sha256, version, width, height, len(found), problem),
    )


# ---------------------------------------------------------------- the step


class FacesStep:
    """Faces in the stored pictures (D144), as a runner step: the processor, after downloads."""

    name, unit, uses, batch = "faces", "pictures", ("cpu",), 8
    power = "low"  # two threads by default: the PC stays usable
    rank = 1  # after the search index and transcripts (D176)
    accepts, produces = ("file:image",), ("face:fingerprint",)
    seconds_each = 0.05
    phase = "finding faces in pictures"
    doctor = "pictures not looked at for faces yet"

    def __init__(self, engine: "Engine", threshold: float, chat_id: int | None = None) -> None:
        self.engine, self.threshold, self.chat_id = engine, threshold, chat_id
        self._groups: Groups | None = None

    @property
    def scope(self) -> str:
        return "this chat" if self.chat_id is not None else "the archive"

    def message_share(self, db: sqlite3.Connection) -> float | None:
        from kept.steps.pipeline import message_share

        ensure(db)
        return message_share(
            db,
            "m.mime LIKE 'image/%' AND f.role NOT LIKE '%sticker%' AND f.role NOT LIKE '%thumbnail%'",
            "EXISTS (SELECT 1 FROM faces_read r WHERE r.sha256 = f.sha256 AND r.version = ?)",
            (self.engine.version,),
            self.chat_id,
        )

    def done_count(self, db: sqlite3.Connection) -> int:
        chat = " AND f.chat_id = ?" if self.chat_id is not None else ""
        ensure(db)
        return db.execute(
            "SELECT count(DISTINCT f.sha256) FROM message_files f JOIN faces_read r USING (sha256) "
            "WHERE f.status = 'stored' AND r.version = ?" + chat,
            (self.engine.version, *([self.chat_id] if self.chat_id is not None else [])),
        ).fetchone()[0]

    def chat_of(self, db: sqlite3.Connection) -> Callable[["Work"], int | None]:
        from kept.steps.pipeline import file_chats

        files = file_chats(db)
        return lambda work: files.get(work.key)

    def pending(self, db: sqlite3.Connection) -> "list[Work]":
        from kept.steps.pipeline import Work

        ensure(db)
        grouped = db.execute("SELECT value FROM faces_meta WHERE name = 'same_person'").fetchone()
        if grouped is not None and float(grouped[0]) != self.threshold:
            count = regroup(db, self.threshold)
            db.commit()
            log.info("faces: grouped again at likeness %s: %s", self.threshold, units.count(count, "group"))
        chat = " AND f.chat_id = ?" if self.chat_id is not None else ""
        return [
            Work(sha)
            for (sha,) in db.execute(
                PICTURES + chat, (self.engine.version, *([self.chat_id] if self.chat_id is not None else []))
            )
        ]

    def process(self, db: sqlite3.Connection, batch: "list[Work]") -> "list[Done]":
        from kept.steps.pipeline import Done
        from kept.store import media

        found: list[Done] = []
        for item in batch:
            started = time.monotonic()
            data = media.bytes_of(db, item.key)
            if data is None:
                found.append(Done(item.key, error="missing from the media store"))
                continue
            try:
                width, height, faces = self.engine.faces(data)
            except ValueError as e:  # not a picture Windows decodes: marked, not tried again
                found.append(Done(item.key, (0, 0, [], str(e))))
                continue
            log.debug(
                "faces of picture %s: %s in %.0f ms",
                item.key[:12],
                units.count(len(faces), "face"),
                (time.monotonic() - started) * 1000,
            )
            found.append(Done(item.key, (width, height, faces, "")))
        return found

    def keep(self, db: sqlite3.Connection, done: "list[Done]") -> None:
        if self._groups is None:
            self._groups = Groups.load(db, self.threshold)
        try:
            for item in done:
                width, height, faces, problem = item.result
                keep_faces(db, self._groups, item.key, self.engine.version, width, height, faces, problem)
            db.execute("INSERT OR IGNORE INTO faces_meta VALUES ('same_person', ?)", (repr(self.threshold),))
            db.commit()
        except BaseException:
            db.rollback()
            raise

    def close(self) -> None:
        self.engine.close()


# ---------------------------------------------------------------- who is who


FaceRow = tuple[int, str, int, float, float, float, float]  # (face id, sha256, n, x, y, w, h)


@dataclass
class Person:
    key: str
    name: str = ""
    hidden: bool = False
    faces: list[FaceRow] = field(default_factory=list)


def _latest_people(db: sqlite3.Connection) -> dict[str, tuple[str, bool, str | None]]:
    """person -> (name, hidden, merged into), from each person's latest row."""
    return {
        r[0]: (r[1], bool(r[2]), r[3])
        for r in db.execute(
            "SELECT person, name, hidden, merged_into FROM overlay_people o WHERE id = "
            "(SELECT max(id) FROM overlay_people WHERE person = o.person)"
        )
    }


def _placed(db: sqlite3.Connection) -> dict[tuple[str, int], str | None]:
    """(sha256, n) -> the person the user put the face with (None: taken out of every one)."""
    return {
        (r[0], r[1]): r[2]
        for r in db.execute(
            "SELECT sha256, n, person FROM overlay_face_people o WHERE id = "
            "(SELECT max(id) FROM overlay_face_people WHERE sha256 = o.sha256 AND n = o.n)"
        )
    }


def _final(key: str | None, latest: dict[str, tuple[str, bool, str | None]]) -> str | None:
    seen: set[str] = set()
    while key in latest and latest[key][2] and key not in seen:
        seen.add(key)
        key = latest[key][2]
    return key


def everyone(db: sqlite3.Connection) -> dict[str, Person]:
    """Every person by key, each with its faces (see the module's docstring for who a face is); none before faces were
    ever looked for (its tables are made then: a page reads through a read-only connection, which cannot)."""
    if not made(db):
        return {}
    latest, placed = _latest_people(db), _placed(db)
    rows = db.execute("SELECT id, sha256, n, x, y, w, h, grp FROM faces").fetchall()
    votes: dict[int, Counter[str | None]] = {}
    for _face_id, sha, n, *_box, grp in rows:
        if (sha, n) in placed and placed[(sha, n)] is not None:
            votes.setdefault(grp, Counter())[_final(placed[(sha, n)], latest)] += 1
    owner = {grp: counter.most_common(1)[0][0] for grp, counter in votes.items()}
    people: dict[str, Person] = {}
    for face_id, sha, n, x, y, w, h, grp in rows:
        if (sha, n) in placed:
            key = _final(placed[(sha, n)], latest) or f"f{face_id}"  # taken out: alone
        else:
            key = owner.get(grp) or f"g{grp}"
        person = people.get(key)
        if person is None:
            name, hidden, _ = latest.get(key, ("", False, None))
            person = people[key] = Person(key, name, hidden, [])
        person.faces.append((face_id, sha, n, x, y, w, h))
    return people


def _write_person(db: sqlite3.Connection, key: str, how: str, **change: str | bool | None) -> None:
    name, hidden, merged = _latest_people(db).get(key, ("", False, None))
    values = {"name": name, "hidden": hidden, "merged_into": merged, **change}
    db.execute(
        "INSERT INTO overlay_people (person, name, hidden, merged_into, at, how) VALUES "
        "(?, ?, ?, ?, datetime('now'), ?)",
        (key, values["name"], int(values["hidden"]), values["merged_into"], how),
    )


def lasting(db: sqlite3.Connection, key: str, how: str) -> str:
    """A person's lasting key: an automatic group (g...) or a lone face (f...) gets one, and its faces are placed with
    it, so the user's word on it outlives the groups and their file."""
    if key.startswith("p"):
        return key
    person = everyone(db).get(key)
    if person is None:
        from kept.core import registry

        raise registry.Refused("no such person: the faces were grouped again; reload the page")
    new = "p" + secrets.token_hex(6)
    _write_person(db, new, how)
    db.executemany(
        "INSERT INTO overlay_face_people (sha256, n, person, at, how) VALUES (?, ?, ?, datetime('now'), ?)",
        [(sha, n, new, how) for _, sha, n, *_ in person.faces],
    )
    return new


def name(db: sqlite3.Connection, key: str, new_name: str, how: str = "viewer") -> str:
    try:
        key = lasting(db, key, how)
        _write_person(db, key, how, name=new_name.strip()[:200])
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return key


def hide(db: sqlite3.Connection, key: str, hidden: bool, how: str = "viewer") -> str:
    try:
        key = lasting(db, key, how)
        _write_person(db, key, how, hidden=hidden)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return key


def merge(db: sqlite3.Connection, keys: list[str], into: str, how: str = "viewer") -> str:
    """Several people as one: `into` keeps its name (or takes the first name among the others)."""
    try:
        target = lasting(db, into, how)
        latest = _latest_people(db)
        names = [latest.get(target, ("",))[0]]
        for key in keys:
            if key == into:
                continue
            source = lasting(db, key, how)
            names.append(_latest_people(db).get(source, ("",))[0])
            _write_person(db, source, how, merged_into=target)
        if not names[0] and any(names):
            _write_person(db, target, how, name=next(n for n in names if n))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return target


def move(db: sqlite3.Connection, sha256: str, n: int, to: str | None, how: str = "viewer") -> str | None:
    """A face put with a person (`to`), or taken out of every one (None)."""
    try:
        if to is not None:
            to = lasting(db, to, how)
        db.execute(
            "INSERT INTO overlay_face_people (sha256, n, person, at, how) VALUES (?, ?, ?, datetime('now'), ?)",
            (sha256, n, to, how),
        )
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return to


# ---------------------------------------------------------------- what the page draws


def crop(db_sizes: dict[str, tuple[int, int]], sha: str, x: float, y: float, w: float, h: float) -> dict[str, Any]:
    """A square around a face, as fractions of its picture (left, top, width, height) for the page's CSS: the face
    and a margin around it, inside the picture."""
    width, height = db_sizes.get(sha, (1, 1))
    side = min(max(w * width, h * height) * 1.6, width, height)
    cw, ch = side / width, side / height
    cx, cy = x + w / 2 - cw / 2, y + h / 2 - ch / 2
    return {
        "sha": sha,
        "x": round(min(max(cx, 0.0), 1 - cw), 4),
        "y": round(min(max(cy, 0.0), 1 - ch), 4),
        "w": round(cw, 4),
        "h": round(ch, 4),
    }


def _sizes(db: sqlite3.Connection, shas: Iterable[str]) -> dict[str, tuple[int, int]]:
    unique = list(set(shas))
    found: dict[str, tuple[int, int]] = {}
    for start in range(0, len(unique), 500):
        part = unique[start : start + 500]
        found |= {
            r[0]: (r[1], r[2])
            for r in db.execute(
                f"SELECT sha256, width, height FROM faces_read WHERE sha256 IN ({','.join('?' * len(part))})", part
            )
        }
    return found


def overview(db: sqlite3.Connection, settings: "Settings") -> dict[str, Any]:
    """The People page: each person seen in two pictures or more (the most seen first), its cover face; how many are
    seen once; how far the step is."""
    people = everyone(db)
    shown = [p for p in people.values() if p.name or len({f[1] for f in p.faces}) >= 2]
    covers = {p.key: max(p.faces, key=lambda f: f[5] * f[6]) for p in shown}
    sizes = _sizes(db, [c[1] for c in covers.values()])
    listed: list[dict[str, Any]] = []
    for p in sorted(shown, key=lambda p: (not p.name, -len({f[1] for f in p.faces}))):
        cover = covers[p.key]
        listed.append(
            {
                "key": p.key,
                "name": p.name,
                "hidden": p.hidden,
                "faces": len(p.faces),
                "pictures": len({f[1] for f in p.faces}),
                "cover": crop(sizes, *cover[1:2], *cover[3:]),
            }
        )
    read = db.execute("SELECT count(*), coalesce(sum(faces), 0) FROM faces_read").fetchone() if made(db) else (0, 0)
    return {
        "people": listed,
        "once": len(people) - len(shown),
        "pictures_read": read[0],
        "faces": read[1],
        "enabled": bool(settings.faces.enabled),
        "same_person": settings.faces.same_person,
    }


def person_view(db: sqlite3.Connection, key: str, limit: int = 300) -> dict[str, Any]:
    """One person's faces (the largest first), each with its message's link."""
    from kept.store import ids

    people = everyone(db)
    person = people.get(key)
    if person is None:
        from kept.core import registry

        raise registry.Refused("no such person: the faces were grouped again; go back to People")
    faces = sorted(person.faces, key=lambda f: -(f[5] * f[6]))[:limit]
    sizes = _sizes(db, [f[1] for f in faces])
    where: dict[str, tuple[int, int, int]] = {}  # a picture: the first message holding it, and its time
    shas = list({f[1] for f in faces})
    for start in range(0, len(shas), 500):
        part = shas[start : start + 500]
        for sha, chat, message, date in db.execute(
            f"SELECT f.sha256, f.chat_id, f.message_id, m.date FROM message_files f JOIN messages m "
            f"USING (chat_id, message_id) WHERE f.status = 'stored' AND f.sha256 IN ({','.join('?' * len(part))}) "
            f"ORDER BY m.date",
            part,
        ):
            where.setdefault(sha, (chat, message, date))
    listed: list[dict[str, Any]] = []
    for _face_id, sha, n, x, y, w, h in faces:
        chat: int | None = None
        message: int | None = None
        date = ""
        href = f"/media/{sha}"
        if sha in where:
            chat, message, sent = where[sha]
            date = datetime.fromtimestamp(sent).strftime("%Y-%m-%d")  # a message's time is Unix time; the day, local
            box = ids.container_of(db, chat)
            if box is not None:
                href = f"/chat/{box}?before={message + 1}#m{message}"
        listed.append(
            {
                "sha": sha,
                "n": n,
                "crop": crop(sizes, sha, x, y, w, h),
                "href": href,
                "date": date,
                "chat": chat,
                "message": message,
            }
        )
    others = [{"key": p.key, "name": p.name} for p in people.values() if p.name and p.key != key]
    return {
        "key": key,
        "name": person.name,
        "hidden": person.hidden,
        "faces": listed,
        "total": len(person.faces),
        "pictures": len({f[1] for f in person.faces}),
        "named": sorted(others, key=lambda o: o["name"].lower()),
    }
