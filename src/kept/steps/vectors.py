"""Search by meaning (D053): texts of the archive turned into vectors, kept in SQLite's vec1, merged with full text.

What gets a vector (Q51, "everything possible"): each message's text (with its link preview), the text read in each
picture and video, and each transcript; a long text is cut into passages that overlap a little. The model runs
through llama.cpp, kept loaded in a llama-server (modes `load` and `server`): the index's on its device while the
step works (D225), a search's in serve on the CPU (D177; Q53); mode `cli` runs the `llama-embedding` tool once per
batch instead. The same vectors either way. Vectors keep the model's first `DIMENSIONS` numbers (Qwen3-Embedding is trained so they stand
alone), normalised, so one table serves either model; a different model re-embeds everything.

Storage, in costly/vectors.sqlite (45-TRANSLATION 5b.3: days of the graphics card, not rebuildable in minutes;
attached as `vectors`): `vector_docs` says what each vector is; the vec1 table
`vector_index` (created with the extension loaded, never by a migration: a connection without vec1 cannot create it)
holds the vectors, rowid = vector_docs.id. Past TRAIN_FROM vectors they are sorted into buckets (vec1's trained
index, `vector_index_trained` says when): a search looks in the nearest FAST_BUCKETS first, then in all of them (the
exact answer) in the background; a vector added later goes to its bucket at once.
"""

import array
import contextlib
import hashlib
import json
import logging
import math
import os
import secrets
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kept.core import config, units
from kept.steps.models import HF, File, Model

if TYPE_CHECKING:
    from kept.core.settings import Settings
    from kept.steps.pipeline import Done, Work

log = logging.getLogger("kept.vectors")

DIMENSIONS = 1024
PASSAGE_CHARS = 1500  # a passage at most: about 400 words, well inside the model's batch of 2048 tokens
OVERLAP_CHARS = 200
SEPARATOR = "\n<#tg-sync#>\n"  # stored inside the vectors' documents: the first name stays
QUERY_INSTRUCTION = "Instruct: Given a search query, retrieve relevant messages, pictures and videos\nQuery: "
VEC1_DLL = config.BIN_DIR / "vec1.dll"
FILE = "vectors.sqlite"  # its own file in the costly level (registry.Tables.file)
ALIAS = FILE.removesuffix(".sqlite")
LLAMA_BIN = config.LLAMA_DIR


from kept.core.registry import Unavailable as _Unavailable  # noqa: E402


class Unavailable(_Unavailable):
    """Search by meaning cannot run here: the reason, for the log and the settings page."""


# ---------------------------------------------------------------- the store


def load_vec1(db: sqlite3.Connection, create: bool = True) -> None:
    """Load SQLite's vec1 into this connection; `create`: make sure its table exists (a read-only connection only
    checks that it does)."""
    if not VEC1_DLL.exists():
        raise Unavailable(f"{VEC1_DLL.name} is not built (scripts\\build-vec1.cmd)")
    try:
        db.enable_load_extension(True)
        db.load_extension(str(VEC1_DLL))
    except (AttributeError, sqlite3.Error) as e:
        raise Unavailable(f"this Python's SQLite cannot load vec1: {e}") from e
    finally:
        with contextlib.suppress(AttributeError):
            db.enable_load_extension(False)
    if create:
        db.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS {ALIAS}.vector_index USING vec1(vector)")
        return
    try:  # read only: the file is attached only when it exists
        there = db.execute(f"SELECT 1 FROM {ALIAS}.sqlite_master WHERE name = 'vector_index'").fetchone()
    except sqlite3.OperationalError:
        there = None
    if not there:
        raise Unavailable("no search index yet: the sync (or `kept steps run`) makes it")


# The index's buckets (Q213; the user: "can we do a immediately and then run b in background?"). Measured on 411k
# vectors (2026-12-24): every vector looked at, 2.6 s a search; trained into 1,024 buckets (6 minutes), the nearest
# 16 of them 72 ms, with 84% of the exact 50 nearest; all of them, exact, 5.2 s. A vector added after training is in
# its bucket at once.
TRAIN_FROM = 20_000  # fewer vectors: each one looked at is fast enough
FAST_BUCKETS = 16
TRAINED = (
    "CREATE TABLE IF NOT EXISTS vector_index_trained (vectors INTEGER NOT NULL, buckets INTEGER NOT NULL, "
    "at TEXT NOT NULL)"
)


def buckets(db: sqlite3.Connection) -> int:
    """How many buckets the index was trained into; 0 before it was."""
    try:
        row = db.execute(f"SELECT buckets FROM {ALIAS}.vector_index_trained").fetchone()
    except sqlite3.Error:
        return 0
    return row[0] if row else 0


def to_train(db: sqlite3.Connection) -> int:
    """The vectors to train the index on now, 0 when not: never trained and past TRAIN_FROM, or twice as many as when
    it was (its buckets drawn for the archive of then)."""
    vectors = db.execute("SELECT count(*) FROM vector_docs").fetchone()[0]
    try:
        row = db.execute(f"SELECT vectors FROM {ALIAS}.vector_index_trained").fetchone()
    except sqlite3.Error:
        row = None
    if vectors < TRAIN_FROM or (row and vectors < 2 * row[0]):
        return 0
    return vectors


def train(vectors: int) -> None:
    """Sort the index's vectors into buckets (vec1_train, then its rebuild), on a connection of its file alone: its
    two minutes of writing never hold the archive."""

    # about 1.6 x the square root (1,026 for 411k vectors), never so many that a bucket would hold under 40
    count = max(1, min(4096, round(math.sqrt(vectors) * 1.6), vectors // 40))
    log.info(
        "search index: sorting %s vectors into %s buckets, so a search looks at a few of them (a few minutes)",
        units.count(vectors), units.count(count),
    )  # fmt: skip
    started = time.monotonic()
    db = sqlite3.connect(config.costly_dir() / FILE, timeout=60)
    try:
        db.enable_load_extension(True)
        db.load_extension(str(VEC1_DLL))
        db.enable_load_extension(False)
        db.execute(TRAINED)
        model = db.execute(
            "SELECT vec1_train(vector, json_object('nbucket', ?, 'nthread', ?)) FROM vector_index_base",
            (count, max(1, (os.cpu_count() or 2) // 2)),
        ).fetchone()[0]
        db.execute("INSERT INTO vector_index (cmd, vector) VALUES ('rebuild', ?)", (model,))
        db.execute("DELETE FROM vector_index_trained")
        db.execute("INSERT INTO vector_index_trained VALUES (?, ?, datetime('now'))", (vectors, count))
        db.commit()
    finally:
        db.close()
    log.info(
        "search index: sorted into %s buckets in %.1f minutes", units.count(count), (time.monotonic() - started) / 60
    )


def pack(vector: list[float]) -> bytes:
    """The model's vector as vec1 stores it: the first DIMENSIONS numbers, normalised, 32-bit floats."""
    head = vector[:DIMENSIONS]
    norm = math.sqrt(sum(x * x for x in head)) or 1.0
    return array.array("f", (x / norm for x in head)).tobytes()


# ---------------------------------------------------------------- what gets a vector


@dataclass(frozen=True)
class Passage:
    kind: str  # message, picture_text, transcript, picture_description
    ref: str  # "<chat_id>:<message_id>" for a message, the file's sha256 otherwise
    chunk: int
    text: str
    text_hash: str


def passages(text: str) -> list[str]:
    """A text cut into passages of at most PASSAGE_CHARS, overlapping by OVERLAP_CHARS, cut at a space if one is near."""
    text = " ".join(text.split())
    if len(text) <= PASSAGE_CHARS:
        return [text] if text else []
    found, start = [], 0
    while start < len(text):
        end = min(len(text), start + PASSAGE_CHARS)
        if end < len(text):
            space = text.rfind(" ", start + PASSAGE_CHARS // 2, end)
            end = space if space > 0 else end
        found.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - OVERLAP_CHARS, start + 1)
    return [p for p in found if p]


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def documents(db: sqlite3.Connection) -> list[tuple[str, str, str]]:
    """(kind, ref, text) of everything with text: messages (their newest version's text and preview), the text read
    in pictures and videos, transcripts. Picture texts and transcripts are per file: a file in several messages is
    embedded once."""
    found = [
        ("message", f"{chat}:{message}", text)
        for chat, message, text in db.execute(
            "SELECT chat_id, message_id, text FROM latest_versions WHERE trim(coalesce(text, '')) != ''"
        )
    ]
    from kept.core import registry

    for published in registry.services("documents"):  # the texts other modules made (D101: never their tables)
        found += published(db)
    return found


# ---------------------------------------------------------------- the engine


class LlamaCli:
    """Mode `cli`, and a command's query: llama.cpp's `llama-embedding`, one run per batch (the model loads each time:
    fine for one batch, not for a sync's trickle of new texts, D225)."""

    name = "llama.cpp"

    def __init__(self, model: Path, device: str = "gpu") -> None:
        self.exe = LLAMA_BIN / "llama-embedding.exe"
        if not self.exe.exists():
            raise Unavailable("llama.cpp is not built (scripts\\build-llama.cmd)")
        if not model.exists():
            raise Unavailable(
                f"the embedding model {model.name} is missing: download it in Settings, Data and models (or `kept models`)"
            )
        self.model, self.device = model, device
        self.title = model.stem  # for people (gpu.py's waits)
        self.version = f"{model.stem}:{DIMENSIONS}"  # stored with every vector: a new model re-embeds
        self.uses_gpu = device == "gpu"

    def embed(self, texts: list[str], query: bool = False) -> list[list[float]]:
        prompts = [(QUERY_INSTRUCTION if query else "") + t.replace(SEPARATOR.strip(), " ") for t in texts]
        with tempfile.TemporaryDirectory(dir=config.temp_dir(), prefix=".embed-") as work:
            source = Path(work) / "in.txt"
            source.write_text(SEPARATOR.join(prompts), encoding="utf-8")
            command = [
                str(self.exe),
                "-m",
                str(self.model),
                "-f",
                str(source),
                "--embd-separator",
                SEPARATOR,
                "--embd-output-format",
                "json",
                "--pooling",
                "last",
                "--embd-normalize",
                "2",
                "-c",
                "2048",
                "-b",
                "2048",
                "-ub",
                "2048",
                "-ngl",
                "99" if self.uses_gpu else "0",
            ]
            started = time.monotonic()
            done = subprocess.run(
                command,
                capture_output=True,
                timeout=600 + 30 * len(texts),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        if done.returncode:
            raise RuntimeError(
                f"llama-embedding stopped with code {done.returncode}: "
                f"{' '.join(done.stderr.decode('utf-8', 'replace')[-400:].split())}"
            )
        data = json.loads(done.stdout.decode("utf-8", "replace"))["data"]
        log.debug(
            "llama-embedding: %s in %.1f s (%s)",
            units.count(len(texts), "text"),
            time.monotonic() - started,
            "query" if query else "documents",
        )
        if len(data) != len(texts):
            raise RuntimeError(f"llama-embedding gave {len(data)} vectors for {len(texts)} texts")
        return [d["embedding"] for d in sorted(data, key=lambda d: d.get("index", 0))]


class LlamaServer:
    """A model kept loaded: llama.cpp's llama-server in embedding mode, 127.0.0.1, a random port and key. The same
    vectors as llama-embedding's (cosine 0.99993 on the same text; 0.99994 on 32 passages of 1,500 characters), so
    either one's index is searched by the other's queries. It ends with its process (core/children.py).

    - Serve's queries (D177), on the CPU: a search started `llama-embedding`, which loaded the 4B model each time, 8 to
      11 s a new query (2026-12-21); loaded, about 1.4 s. Started on first use (or `warm`: the search box focused),
      stopped after IDLE_SECONDS without a query.
    - The index (D225), on its device: loaded at the step's first batch and stopped when the step gives up the card
      or ends (EmbeddingStep.close). A sync's new texts come 8 to 11 at a time, and loading the 4B model was most of
      each 6 to 10 s batch: the card ran hot and cooled every 15 s for hours (2026-12-26)."""

    name = "llama.cpp"
    IDLE_SECONDS = 1800.0

    def __init__(self, model: Path, device: str = "cpu", for_index: bool = False) -> None:
        self.exe = LLAMA_BIN / "llama-server.exe"
        if not self.exe.exists():
            raise Unavailable("llama.cpp is not built (scripts\\build-llama.cmd)")
        if not model.exists():
            raise Unavailable(
                f"the embedding model {model.name} is missing: download it in Settings, Data and models (or `kept models`)"
            )
        self.model = model
        self.title = model.stem
        self.version = f"{model.stem}:{DIMENSIONS}"  # as LlamaCli's: the same vectors
        self.uses_gpu = device == "gpu"
        self.for_index = for_index  # its owner stops it (the step's close), not an idle watch
        self._lock = threading.Lock()
        self._server: subprocess.Popen[bytes] | None = None
        self._base = self._key = ""
        self._used = 0.0
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost: never a proxy

    def _running(self) -> bool:
        return self._server is not None and self._server.poll() is None

    def _start(self) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self._key = secrets.token_urlsafe(16)
        command = [
            str(self.exe),
            "-m",
            str(self.model),
            "--embedding",
            "--pooling",
            "last",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--api-key",
            self._key,
            "--no-webui",
            "--offline",
            "-c",
            "2048",
            "-b",
            "2048",
            "-ub",
            "2048",
            "-ngl",
            "99" if self.uses_gpu else "0",
        ]
        started = time.monotonic()
        self._server = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        from kept.core import children

        children.end_with_this_process(self._server)  # it outlived serve once, and held llama's DLLs (2026-12-21)
        self._base = f"http://127.0.0.1:{port}"
        while time.monotonic() - started < 300:
            if self._server.poll() is not None:
                raise RuntimeError(f"{self.title}: llama-server stopped while loading the model")
            try:
                self._opener.open(
                    urllib.request.Request(self._base + "/health", headers={"Authorization": f"Bearer {self._key}"}),
                    timeout=2,
                )
                log.info(
                    "search by meaning: %s loaded in %.1f s on the %s, kept loaded for %s",
                    self.title,
                    time.monotonic() - started,
                    "GPU" if self.uses_gpu else "CPU",
                    "the search index while it has work" if self.for_index else "searches",
                )
                if not self.for_index:
                    threading.Thread(target=self._idle_watch, name="embed-idle", daemon=True).start()
                return
            except OSError:
                time.sleep(0.2)
        self.close()
        raise RuntimeError(f"{self.title}: llama-server did not get ready in 5 minutes")

    def _idle_watch(self) -> None:
        server = self._server
        while True:
            time.sleep(60)
            with self._lock:
                if self._server is not server or not self._running():
                    return
                if time.monotonic() - self._used >= self.IDLE_SECONDS:
                    log.info(
                        "search by meaning: %s unloaded (no search for %d minutes)",
                        self.title,
                        int(self.IDLE_SECONDS // 60),
                    )
                    self._stop()
                    return

    def warm(self) -> None:
        """Loaded now (a search is about to be typed), if it is not."""
        with self._lock:
            self._used = time.monotonic()
            if not self._running():
                self._start()

    def embed(self, texts: list[str], query: bool = False) -> list[list[float]]:
        prompts = [(QUERY_INSTRUCTION if query else "") + t for t in texts]
        with self._lock:
            self._used = time.monotonic()
            if not self._running():
                self._start()
            base, key = self._base, self._key
        started = time.monotonic()
        request = urllib.request.Request(
            base + "/v1/embeddings",
            data=json.dumps({"input": prompts}).encode("utf-8"),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )
        wait = 600 + 30 * len(texts) if self.for_index else 120  # an index's batch, on the CPU too: LlamaCli's bound
        data = json.load(self._opener.open(request, timeout=wait))["data"]
        log.debug(
            "llama-server: %s in %.1f s (%s)",
            units.count(len(texts), "text"),
            time.monotonic() - started,
            "query" if query else "documents",
        )
        if len(data) != len(texts):
            raise RuntimeError(f"llama-server gave {len(data)} vectors for {len(texts)} texts")
        return [d["embedding"] for d in sorted(data, key=lambda d: d.get("index", 0))]

    def _stop(self) -> None:
        server = self._server
        if server is not None and server.poll() is None:
            server.terminate()
            try:
                server.wait(30)
            except subprocess.TimeoutExpired:
                server.kill()
        self._server = None

    def close(self) -> None:
        with self._lock:
            if self.for_index and self._running():
                log.info("search by meaning: %s unloaded (the search index gave up the card or is done)", self.title)
            self._stop()


RESIDENT_QUERIES = False  # serve sets it: its searches embed through a model kept loaded (D177); a command, through cli
Engine = LlamaCli | LlamaServer  # an index's (cli) or a search's (either)
_resident: dict[Path, LlamaServer] = {}
_resident_lock = threading.Lock()


def resident(model: Path) -> LlamaServer:
    """The one kept-loaded query engine of this model in this process."""
    with _resident_lock:
        if model not in _resident:
            _resident[model] = LlamaServer(model)
        return _resident[model]


def _searched(
    db: sqlite3.Connection, query: str, where_sql: str, args: list[Any], limit: int, exhaustive: bool = False
) -> list[tuple[int, int, str, str]]:
    """The `search` service (D101): (chat, message, kind of text, passage) by meaning, the search's filters applied."""
    if not _settings_now().search.meaning:
        raise Unavailable("search by meaning is off (Settings)")
    engine = engine_from(_settings_now(), for_query=True)
    if engine is None:
        raise Unavailable("its model or llama.cpp is missing (Settings, This PC)")
    hits = explained(db, engine, query, limit, where_sql, args, exhaustive)
    kept = {(c, m) for c, m, _ in filtered(db, [(c, m, 0.0) for c, m, _, _ in hits], where_sql, args)}
    return [h for h in hits if (h[0], h[1]) in kept][:limit]  # a file's other messages may fall outside the filters


def _keep_loaded() -> None:
    global RESIDENT_QUERIES
    RESIDENT_QUERIES = True


def warm(settings: "Settings") -> bool:
    """Load the query model now if serve keeps one (the search box was focused); False when it does not."""
    engine = engine_from(settings, for_query=True)
    if not isinstance(engine, LlamaServer):
        return False
    engine.warm()
    return True


MODELS = {
    "4b": "Qwen3-Embedding-4B-Q4_K_M.gguf",  # in the models folder (config.model_path)
    "0.6b": "Qwen3-Embedding-0.6B-Q8_0.gguf",
}


def engine_from(settings: "Settings", for_query: bool = False) -> Engine | None:
    """The configured embedding engine, or None (off, or it cannot run here: logged). `for_query`: a search's one
    short text, on the CPU in mode cli (loading the model onto the GPU for one query costs more than it saves, and
    Whisper may hold the GPU)."""
    rules = settings.search
    if not rules.meaning:
        return None
    try:
        return engine_for(rules, for_query)
    except Unavailable as e:
        log.warning("search by meaning off: %s", e)
        return None


def engine_for(rules: "SearchSettings", for_query: bool = False) -> Engine:
    """The engine [search] asks for; Unavailable when it cannot run here. Mode `cli`: a process per batch, always.
    Otherwise a query in serve: the model kept loaded on the CPU (D177), in a command a process; the index: its own
    server on its device, loaded while the step works (D225)."""
    model = config.model_path(MODELS.get(rules.embedding_model, rules.embedding_model))
    if rules.embedding_mode == "cli":
        return LlamaCli(model, "cpu" if for_query else rules.embedding_device)
    if not for_query:
        return LlamaServer(model, rules.embedding_device, for_index=True)
    return resident(model) if RESIDENT_QUERIES else LlamaCli(model, "cpu")


# ---------------------------------------------------------------- the step (D061)


class EmbeddingStep:
    """Vectors for every text not embedded yet by this model (or changed since): GPU, after the steps that make text."""

    name, phase, unit = "embeddings", "making the search index", "passages"
    doctor = "texts not in the search by meaning"  # the Doctor's line for what is pending (D138)
    power = "high"  # an embedding model on the graphics card (D132)
    accepts, produces = ("text:",), ()  # every text; its vectors are its own (D101), reached by search
    seconds_each = 0.05  # a passage, until this run measures its own pace
    batch = 32

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.uses = ("gpu",) if getattr(engine, "uses_gpu", False) else ("cpu",)
        self._loaded = False

    scope = "the archive"  # the index is of every chat
    locks = (("index", "write"),)  # one run writes the index (D150): a second would embed the same passages

    def close(self) -> None:
        """The pipeline calls it when the step gives up the card or ends: its kept-loaded model stops (D225); the next
        batch loads it again."""
        if isinstance(self.engine, LlamaServer):
            self.engine.close()

    def message_share(self, db: sqlite3.Connection) -> float | None:
        """Of the messages with text, those whose text is in the index by this model (Q118; every chat)."""
        total, done = db.execute(
            "SELECT count(*), coalesce(sum(EXISTS (SELECT 1 FROM vector_docs d WHERE d.kind = 'message' AND "
            "d.ref = l.chat_id || ':' || l.message_id AND d.model = ?)), 0) FROM latest_versions l "
            "WHERE trim(coalesce(l.text, '')) != ''",
            (self.engine.version,),
        ).fetchone()
        return done / total if total else None

    def done_count(self, db: sqlite3.Connection) -> int:
        """Passages already embedded by this model: the bar counts them too."""
        return db.execute("SELECT count(*) FROM vector_docs WHERE model = ?", (self.engine.version,)).fetchone()[0]

    def chat_of(self, db: sqlite3.Connection) -> Callable[["Work"], int | None]:
        """Each passage's chat, for the main page's order (D135): a message's from its ref (chat:message), a text read
        in a file from the file's chat."""
        from kept.steps.pipeline import file_chats

        files = file_chats(db)

        def of(work: "Work") -> int | None:
            kind, ref, _ = work.key.split("|", 2)
            if kind == "message":
                return int(ref.split(":", 1)[0])
            return files.get(ref)

        return of

    def pending(self, db: sqlite3.Connection) -> "list[Work]":
        from kept.steps.pipeline import Work

        if vectors := to_train(db):  # the buckets first: searches look in a few of them (Q213)
            try:
                train(vectors)
            except sqlite3.Error as e:  # searched one by one meanwhile: slower, never wrong
                log.warning("search index: not sorted into buckets: %s", e)

        done = {
            (kind, ref, chunk): text_hash
            for kind, ref, chunk, text_hash in db.execute(
                "SELECT kind, ref, chunk, text_hash FROM vector_docs WHERE model = ?", (self.engine.version,)
            )
        }
        work: list[Work] = []
        for kind, ref, text in documents(db):
            for chunk, part in enumerate(passages(text)):
                digest = _hash(part)
                if done.get((kind, ref, chunk)) != digest:
                    work.append(Work(f"{kind}|{ref}|{chunk}", Passage(kind, ref, chunk, part, digest)))
        return work

    def process(self, db: sqlite3.Connection, batch: "list[Work]") -> "list[Done]":
        from kept.steps.pipeline import Done

        try:
            vectors = self.engine.embed([w.payload.text for w in batch])
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as e:
            return [Done(w.key, error=str(e)) for w in batch]
        return [Done(w.key, (w.payload, pack(v))) for w, v in zip(batch, vectors, strict=True)]

    def keep(self, db: sqlite3.Connection, done: "list[Done]") -> None:
        if not self._loaded:
            load_vec1(db)
            self._loaded = True
        for item in done:
            passage, blob = item.result
            old = db.execute(
                "SELECT id FROM vector_docs WHERE kind = ? AND ref = ? AND chunk = ? AND model = ?",
                (passage.kind, passage.ref, passage.chunk, self.engine.version),
            ).fetchone()
            if old:
                db.execute("DELETE FROM vector_index WHERE rowid = ?", (old[0],))
                db.execute("DELETE FROM vector_docs WHERE id = ?", (old[0],))
            row = db.execute(
                "INSERT INTO vector_docs (kind, ref, chunk, text_hash, model, made_at) VALUES "
                "(?, ?, ?, ?, ?, datetime('now'))",
                (passage.kind, passage.ref, passage.chunk, passage.text_hash, self.engine.version),
            ).lastrowid
            db.execute("INSERT INTO vector_index (rowid, vector) VALUES (?, ?)", (row, blob))
        db.commit()


# ---------------------------------------------------------------- searching


_EXHAUSTIVE: dict[tuple[bytes, str, int], tuple[float, list[tuple[str, str, int, float]]]] = {}
EXHAUSTIVE_HOLD_SECONDS = 600  # the background's exact answer, kept for the page that asks for it next


def nearest_passages(
    db: sqlite3.Connection, vector: bytes, model: str, limit: int = 50, exhaustive: bool = False
) -> list[tuple[str, str, int, float]]:
    """(kind, ref, passage number, distance) of the passages nearest a packed query vector, closest first, the best
    passage of each document. A trained index looks in its nearest FAST_BUCKETS buckets; `exhaustive`, in every one (5 s
    on 411k vectors, so held a while)."""
    trained = buckets(db)
    key = (vector, model, limit)
    if exhaustive and trained:
        held = _EXHAUSTIVE.get(key)
        if held and time.monotonic() - held[0] < EXHAUSTIVE_HOLD_SECONDS:
            return held[1]
    rows = db.execute(
        "SELECT d.kind, d.ref, d.chunk, vec1_cos_distance(?, i.vector) AS distance FROM "
        "vector_index(?, json_object('K', ?, 'nprobe', ?)) i JOIN vector_docs d ON d.id = i.rowid WHERE d.model = ? "
        "ORDER BY distance",
        (vector, vector, limit * 3, (trained if exhaustive else FAST_BUCKETS) or FAST_BUCKETS, model),
    ).fetchall()
    found: list[tuple[str, str, int, float]] = []
    seen: set[tuple[str, str]] = set()
    for kind, ref, chunk, distance in rows:
        if (kind, ref) not in seen:
            seen.add((kind, ref))
            found.append((kind, ref, chunk, distance))
    if exhaustive and trained:
        for old in [k for k, (at, _) in _EXHAUSTIVE.items() if time.monotonic() - at >= EXHAUSTIVE_HOLD_SECONDS]:
            del _EXHAUSTIVE[old]
        _EXHAUSTIVE[key] = (time.monotonic(), found[:limit])
        return _EXHAUSTIVE[key][1]
    return found[:limit]


def nearest(db: sqlite3.Connection, vector: bytes, model: str, limit: int = 50) -> list[tuple[str, str, float]]:
    """(kind, ref, distance) of the passages nearest a packed query vector, closest first, one per document."""
    return [(kind, ref, distance) for kind, ref, _, distance in nearest_passages(db, vector, model, limit)]


PASSAGE_KINDS = {"message": "", "picture_text": "text in a picture", "picture_description": "a picture's description",
                 "transcript": "what is said"}  # fmt: skip


def passage_text(db: sqlite3.Connection, kind: str, ref: str, chunk: int) -> str:
    """The passage a search by meaning matched (D184): the same text the index embedded, cut the same way."""
    if kind == "message":
        chat, message = (int(x) for x in ref.split(":"))
        row = db.execute(
            "SELECT text FROM latest_versions WHERE chat_id = ? AND message_id = ?", (chat, message)
        ).fetchone()
        text = (row[0] if row else "") or ""
    else:
        from kept.core import registry

        text = next(
            (t for published in registry.services("documents") for k, r, t in published(db, ref) if k == kind),
            "",
        )
    parts = passages(text)
    return parts[chunk] if 0 <= chunk < len(parts) else (parts[0] if parts else "")


def _holding(db: sqlite3.Connection, files: set[str]) -> dict[str, list[tuple[int, int]]]:
    """The messages holding each file, in one query: asked one file at a time, each walked every stored file (no
    index by hash), 45 ms a file, 4.5 s of a search (2026-12-24, 87-SLOW-PLACES)."""
    found: dict[str, list[tuple[int, int]]] = {}
    shas = sorted(files)
    for start in range(0, len(shas), 400):
        chunk = shas[start : start + 400]
        for sha, chat, message in db.execute(
            "SELECT DISTINCT sha256, chat_id, message_id FROM message_files WHERE status = 'stored' AND sha256 IN "
            f"({','.join('?' * len(chunk))}) ORDER BY chat_id, message_id",
            chunk,
        ):
            found.setdefault(sha, []).append((chat, message))
    return found


def messages_of(db: sqlite3.Connection, hits: list[tuple[str, str, float]]) -> list[tuple[int, int, float]]:
    """(chat_id, message_id, distance) for passage hits: a message's own, and every message holding a file."""
    holding = _holding(db, {ref for kind, ref, _ in hits if kind != "message"})
    found: list[tuple[int, int, float]] = []
    seen: set[tuple[int, int]] = set()
    for kind, ref, distance in hits:
        if kind == "message":
            chat, message = (int(x) for x in ref.split(":"))
            pairs = [(chat, message)]
        else:
            pairs = holding.get(ref, [])
        for pair in pairs:
            if tuple(pair) not in seen:
                seen.add(tuple(pair))
                found.append((pair[0], pair[1], distance))
    return found


_QUERY_CACHE: dict[tuple[str, str], bytes] = {}  # (model, query) -> packed vector: a repeated search is instant
_QUERY_CACHE_SIZE = 200
QUERIES_KEPT = 5000  # on disk: a query's vector costs a second on the CPU (the user: "you can cache search vectors")


def queries_path() -> Path:
    return config.rebuild_dir() / "search" / "queries.sqlite"


def _forget_queries() -> None:
    _QUERY_CACHE.clear()


def _queries() -> sqlite3.Connection:
    """The queries' vectors on disk, kept across restarts: by a hash of the model and the query, never its words."""
    path = queries_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=5)
    db.execute("CREATE TABLE IF NOT EXISTS queries (key TEXT PRIMARY KEY, vector BLOB NOT NULL, used REAL NOT NULL)")
    return db


def query_vector(engine: Engine, query: str) -> bytes:
    """The query's vector: from memory, else from disk, else made (a second on the CPU: the card is the index's)."""
    key = (engine.version, " ".join(query.lower().split()))
    if key in _QUERY_CACHE:
        return _QUERY_CACHE[key]
    digest = hashlib.sha256("\n".join(key).encode("utf-8")).hexdigest()
    vector = None
    with contextlib.suppress(sqlite3.Error, OSError), contextlib.closing(_queries()) as db:
        row = db.execute("SELECT vector FROM queries WHERE key = ?", (digest,)).fetchone()
        vector = row[0] if row else None
    if vector is None:
        vector = pack(engine.embed([query], query=True)[0])
    with contextlib.suppress(sqlite3.Error, OSError), contextlib.closing(_queries()) as db:  # a cache: never in the way
        db.execute("INSERT OR REPLACE INTO queries VALUES (?, ?, ?)", (digest, vector, time.time()))
        db.execute(
            "DELETE FROM queries WHERE key NOT IN (SELECT key FROM queries ORDER BY used DESC LIMIT ?)", (QUERIES_KEPT,)
        )
        db.commit()
    if len(_QUERY_CACHE) >= _QUERY_CACHE_SIZE:
        _QUERY_CACHE.pop(next(iter(_QUERY_CACHE)))
    _QUERY_CACHE[key] = vector
    return vector


def search(db: sqlite3.Connection, engine: Engine, query: str, limit: int = 50) -> list[tuple[int, int, float]]:
    """Messages by meaning for a query: (chat_id, message_id, distance), closest first. Loads vec1 here."""
    load_vec1(db, create=False)
    return messages_of(db, nearest(db, query_vector(engine, query), engine.version, limit))[:limit]


WITHIN_AT_MOST = 30_000  # filtered messages whose passages are ranked one by one (a chat: 0.2 s); more: the index's
WIDER = 20  # ... and then the index's nearest, this many times the results asked for, before the filters (D187)


def within(
    db: sqlite3.Connection, vector: bytes, model: str, where_sql: str, args: list[Any], limit: int
) -> list[tuple[str, str, int, float]] | None:
    """(kind, ref, passage number, distance) of the nearest passages among the messages a search's filters keep, and
    the texts found in their stored files; None when the filters keep more than WITHIN_AT_MOST (ranking them one by one
    would be slow). The archive's nearest 100 filtered afterwards missed what the user looked for: lampwick's post was 33rd
    of lampwick's own 1,792 passages and far from the archive's first 100 (D187)."""
    kept = db.execute(f"SELECT m.chat_id, m.message_id FROM messages m WHERE 1 = 1{where_sql}", args).fetchmany(
        WITHIN_AT_MOST + 1
    )
    if len(kept) > WITHIN_AT_MOST:
        return None
    db.execute("CREATE TEMP TABLE IF NOT EXISTS meaning_within (kind TEXT NOT NULL, ref TEXT NOT NULL)")
    db.execute("DELETE FROM temp.meaning_within")
    db.executemany("INSERT INTO temp.meaning_within VALUES ('message', ?)", [(f"{c}:{m}",) for c, m in kept])
    files = {
        sha
        for start in range(0, len(kept), 400)
        for (sha,) in db.execute(
            "SELECT DISTINCT sha256 FROM message_files WHERE status = 'stored' AND (chat_id, message_id) IN "
            f"(VALUES {','.join('(?, ?)' for _ in kept[start : start + 400])})",
            [x for pair in kept[start : start + 400] for x in pair],
        )
    }
    db.executemany(
        "INSERT INTO temp.meaning_within VALUES (?, ?)",
        [(kind, sha) for sha in files for kind in PASSAGE_KINDS if kind != "message"],
    )
    rows = db.execute(
        "SELECT d.kind, d.ref, d.chunk, vec1_cos_distance(?, i.vector) AS distance FROM temp.meaning_within w "
        "JOIN vector_docs d ON d.kind = w.kind AND d.ref = w.ref AND d.model = ? JOIN vector_index i ON i.rowid = d.id "
        "ORDER BY distance LIMIT ?",
        (vector, model, limit * 3),
    ).fetchall()
    db.execute("DELETE FROM temp.meaning_within")
    found: list[tuple[str, str, int, float]] = []
    seen: set[tuple[str, str]] = set()
    for kind, ref, chunk, distance in rows:
        if (kind, ref) not in seen:
            seen.add((kind, ref))
            found.append((kind, ref, chunk, distance))
    return found[:limit]


def explained(
    db: sqlite3.Connection,
    engine: Engine,
    query: str,
    limit: int = 50,
    where_sql: str = "",
    args: list[Any] | None = None,
    exhaustive: bool = False,
) -> list[tuple[int, int, str, str]]:
    """Messages by meaning for a query, closest first, each with where its passage was and the passage itself:
    (chat_id, message_id, kind of text, passage) (D184: a result by meaning shows why it came). With a search's
    filters, among the messages they keep (D187)."""
    load_vec1(db, create=False)
    vector = query_vector(engine, query)
    hits = within(db, vector, engine.version, where_sql, args or [], limit) if where_sql else None
    if hits is None:  # no filters, or too wide for one by one: the index's nearest, more of them when filtered after
        hits = nearest_passages(db, vector, engine.version, limit * WIDER if where_sql else limit, exhaustive)
    found: list[tuple[int, int, str, str]] = []
    seen: set[tuple[int, int]] = set()
    holding = _holding(db, {ref for kind, ref, _, _ in hits if kind != "message"})
    for kind, ref, chunk, _ in hits:
        text = passage_text(db, kind, ref, chunk)
        own = [tuple(int(x) for x in ref.split(":"))] if kind == "message" else holding.get(ref, [])
        for chat, message in own:
            if (chat, message) not in seen:
                seen.add((chat, message))
                found.append((chat, message, PASSAGE_KINDS.get(kind, kind), text))
    return found[: limit * WIDER if where_sql else limit]  # filtered after: the wider set, for the filters to cut


def filtered(
    db: sqlite3.Connection, hits: list[tuple[int, int, float]], where_sql: str, args: list[Any]
) -> list[tuple[int, int, float]]:
    """The hits that also pass a search's filters: `where_sql` is " AND ..." on `m` (messages), as smart.py makes."""
    if not hits:
        return []
    kept: set[tuple[int, int]] = set()
    for start in range(0, len(hits), 400):
        chunk = hits[start : start + 400]
        pairs = ",".join("(?, ?)" for _ in chunk)
        flat = [x for c, m, _ in chunk for x in (c, m)]
        kept |= {
            (r[0], r[1])
            for r in db.execute(
                f"SELECT m.chat_id, m.message_id FROM messages m WHERE (m.chat_id, m.message_id) IN (VALUES {pairs})"
                f"{where_sql}",
                (*flat, *args),
            )
        }
    return [h for h in hits if (h[0], h[1]) in kept]


def by_meaning(
    db: sqlite3.Connection,
    settings: "Settings",
    query: str,
    where_sql: str = "",
    args: list[Any] | None = None,
    limit: int = 100,
) -> list[tuple[int, int, float]]:
    """Search by meaning for a search box: the configured model on the CPU, the search's filters applied. Raises
    Unavailable (with why) when it cannot run: the caller searches by words alone."""
    if not settings.search.meaning:
        raise Unavailable("search by meaning is off (Settings)")
    engine = engine_from(settings, for_query=True)
    if engine is None:
        raise Unavailable("its model or llama.cpp is missing (Settings, This PC)")
    return filtered(db, search(db, engine, query, limit), where_sql, args or [])


def stats(db: sqlite3.Connection) -> dict[str, Any]:
    try:
        rows = db.execute("SELECT model, count(*) FROM vector_docs GROUP BY model").fetchall()
    except sqlite3.Error:
        return {}
    return {model: n for model, n in rows}


# ---------------------------------------------------------------- the module (D101)

from dataclasses import dataclass  # noqa: E402
from typing import Any  # noqa: E402


@dataclass(frozen=True)
class SearchSettings:
    """Search by meaning (vectors.py, D053)."""

    meaning: bool = True  # make vectors and merge them into searches (needs llama.cpp, a model, vec1)
    embedding_model: str = "4b"  # "4b" (Qwen3-Embedding-4B Q4_K_M, Q56), "0.6b", or a model file's path
    embedding_mode: str = "load"  # load and server: kept loaded (D177, D225); cli: a process per batch (Q53)
    embedding_device: str = "gpu"  # gpu or cpu, for indexing


def parse_settings(values: dict[str, Any]) -> SearchSettings:
    defaults = SearchSettings()
    found = SearchSettings(
        **{
            name: type(getattr(defaults, name))(values.get(name, getattr(defaults, name)))
            for name in SearchSettings.__dataclass_fields__
        }
    )
    if found.embedding_mode not in ("load", "cli", "server"):
        raise ValueError(f"unknown embedding mode {found.embedding_mode!r} (load, cli, server)")
    if found.embedding_device not in ("gpu", "cpu"):
        raise ValueError(f"unknown embedding device {found.embedding_device!r} (gpu, cpu)")
    return found


def _steps(settings: "Settings", chat_id: int | None = None, label: str = "") -> list[EmbeddingStep]:
    # the search index: every chat at once
    return [EmbeddingStep(engine)] if (engine := engine_from(settings)) else []


def _health(current: "Settings") -> dict[str, Any]:
    """Search by meaning: whether its pieces are here, and how much is indexed."""
    from kept.core import config, units

    what = "Search by meaning"
    if not current.search.meaning:
        return {"what": what, "state": "off", "detail": "off"}
    missing = []
    if not VEC1_DLL.exists():
        missing.append(("vec1", "scripts\\build-vec1.cmd"))
    if not (LLAMA_BIN / "llama-embedding.exe").exists():
        missing.append(("llama.cpp", "scripts\\build-llama.cmd"))
    model = config.model_path(MODELS.get(current.search.embedding_model, current.search.embedding_model))
    if missing:
        return {
            "what": what,
            "state": "warn",
            "detail": "not built: " + ", ".join(m for m, _ in missing),
            "where": "a Command Prompt in the project folder",
            "commands": [c for _, c in missing],
        }
    if not model.exists():
        return {
            "what": what,
            "state": "warn",
            "detail": f"the model {model.name} is missing: Download it under Data and models (Settings)",
        }
    try:
        from kept.store import archive

        db = archive.connect_readonly()
        try:
            count = sum(stats(db).values())
        finally:
            db.close()
    except sqlite3.Error:
        count = 0
    return {"what": what, "state": "ok", "detail": f"{model.name}; {units.count(count, 'passage')} indexed"}


def health(current: "Settings") -> list[dict[str, Any]]:
    """This PC, for search by meaning: its pieces built, its model, how much is indexed."""
    return [_health(current)]


# Its tables in its own file (D101: declared here; archive.own_scripts makes them in a new or lost file; archive 66
# moved them there from derived.sqlite)
SCHEMA = """
CREATE TABLE vectors.vector_docs (
        id          INTEGER PRIMARY KEY,
        kind        TEXT NOT NULL,          -- message, picture_text, transcript
        ref         TEXT NOT NULL,          -- "<chat_id>:<message_id>", or a file's sha256
        chunk       INTEGER NOT NULL,       -- the passage's number within its text
        text_hash   TEXT NOT NULL,          -- the passage as embedded: a changed text is embedded again
        model       TEXT NOT NULL,          -- "<model file>:<dimensions>": a new model embeds everything again
        made_at     TEXT NOT NULL,
        UNIQUE (kind, ref, chunk, model)
    );
"""


def _erase_chat(db: sqlite3.Connection, chat: int, shas: str) -> int:
    """The vectors of a chat's messages and of its files alone (`shas`: their hashes as a JSON list), deleted: their
    passages' rows and the index's. How many passages."""
    if not db.execute("SELECT 1 FROM pragma_database_list WHERE name = ?", (ALIAS,)).fetchone():
        return 0
    ids = [
        r[0]
        for r in db.execute(
            f"SELECT id FROM {ALIAS}.vector_docs WHERE (kind = 'message' AND ref LIKE ?) "
            "OR ref IN (SELECT value FROM json_each(?))",
            (f"{chat}:%", shas),
        )
    ]
    for one in ids:
        try:
            db.execute(f"DELETE FROM {ALIAS}.vector_index WHERE rowid = ?", (one,))
        except sqlite3.OperationalError:  # the index's module not loaded here: its rows go with the next rebuild
            break
    db.executemany(f"DELETE FROM {ALIAS}.vector_docs WHERE id = ?", [(i,) for i in ids])
    return len(ids)


def _settings_now() -> "Settings":
    from kept.core import settings

    return settings.load()


from kept.core import components, registry  # noqa: E402

# What it needs to run (D239): told once, read by its circle and the Doctor
CONDITIONS = (
    components.Condition(
        "embeddings.enabled", components.SETTING,
        lambda settings, chosen: "" if settings.search.meaning else "off in Settings",
    ),
    components.Condition(
        "embeddings.runs", components.HERE,
        lambda settings, chosen: "" if components.quietly(log, lambda: engine_from(settings)) is not None
        else "llama.cpp or its model is missing (Models)",
    ),
)  # fmt: skip
COMPONENT = components.Component(
    "embeddings", "Search by meaning", conditions=tuple(c.id for c in CONDITIONS), step=EmbeddingStep.name,
    what=EmbeddingStep.doctor, unit="passage",
)  # fmt: skip

# Its settings, as the settings page and `kept settings` show them (D101: published by the module)
SECTION = (
    "🔎",
    "Search by meaning",
    "Vectors of every text (messages, text in pictures and videos, transcripts), "
    "made on this PC, merged with the search by words.",
    False,
)
DECLARES = {
    "search.meaning": dict(
        label="Search by meaning",
        kind="bool",
        help="Make the search index after each sync, and merge its matches into searches. Needs "
        'llama.cpp, the model and vec1 ("This PC" says what is missing).',
        applies="sync",
    ),
    "search.embedding_model": dict(
        label="Model",
        kind="choice",
        choices={"4b": "Qwen3-Embedding 4B (better, 2.5 GB)", "0.6b": "Qwen3-Embedding 0.6B (faster, 0.6 GB)"},
        help="A different model makes the whole index again.",
        applies="sync",
    ),
    "search.embedding_device": dict(
        label="Index on",
        kind="choice",
        choices={"gpu": "the GPU", "cpu": "the CPU"},
        help="Searches themselves use the CPU for their one short text.",
        applies="sync",
    ),
    "search.embedding_mode": dict(
        label="Model runs",
        kind="choice",
        advanced=True,
        choices={
            "load": "kept loaded (fastest)",
            "cli": "a process per batch",
            "server": "llama-server on this PC",
        },
        help="How texts are turned into the model's numbers. Kept loaded: the viewer keeps the model in memory "
        "(about 2.5 GB with the 4B model) from the first search, or from a click in the search box, until 30 "
        "minutes without one; then a search takes about a second, not ten. Making the index keeps it loaded "
        "on its device while there is work, and lets it go when another step needs the card or the index is "
        "done. A process per batch: the model loads for every search and every batch of the index.",
        applies="now",
    ),
}


def _embedding_needed(size: str) -> Callable[["Settings"], str]:
    def needed(settings: "Settings") -> str:
        return "search by meaning is on" if settings.search.meaning and settings.search.embedding_model == size else ""

    return needed


DOWNLOADS = tuple(
    Model(
        f"embedding-{size}",
        title,
        what,
        (File(name, f"{HF}/Qwen/Qwen3-Embedding-{size.upper()}-GGUF/resolve/main/{name}", byte_size, sha256),),
        needed=_embedding_needed(size),
    )
    for size, title, what, name, byte_size, sha256 in (
        (
            "4b",
            "Qwen3-Embedding 4B (Q4_K_M)",
            "search by meaning (the default, better)",
            MODELS["4b"],
            2496703776,
            "2b0cf8f17b4c723c27303015383c27ec4bf2d8314bb677d05e920dd70bb0f16b",
        ),
        (
            "0.6b",
            "Qwen3-Embedding 0.6B (Q8_0)",
            "search by meaning (smaller, faster)",
            MODELS["0.6b"],
            639150592,
            "06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439",
        ),
    )
)

registry.register(
    registry.Plugin(
        "embeddings",
        "The search index by meaning",
        contributes={
            "kept.stages": (  # texts need no files: a sync without downloads still indexes what it read
                registry.Stage(
                    "making the search index",
                    "🧭",
                    "Search index",
                    70,
                    off=components.off("embeddings"),
                    held=components.held("embeddings"),
                ),
            ),
            "kept.levels": (
                {  # Light: none; Recommended the small model, Best the bigger one (D215)
                    "light": {"settings": {"search.meaning": False}},
                    "recommended": {
                        "settings": {"search.meaning": True, "search.embedding_model": "0.6b"},
                        "models": ["embedding-0.6b"],
                    },
                    "best": {
                        "settings": {"search.meaning": True, "search.embedding_model": "4b"},
                        "models": ["embedding-4b"],
                    },
                },
            ),
            "kept.guide-checks": ({"Search by meaning": ("Search by meaning", True)},),
            "kept.settings": (
                registry.SettingsSection(
                    key="search", section=SECTION, declares=DECLARES, defaults=SearchSettings, parse=parse_settings
                ),
            ),
            "kept.health": (health,),
            "kept.dataflow": (
                registry.Dataflow(
                    accepts=EmbeddingStep.accepts,
                    produces=EmbeddingStep.produces,
                    publishes=("search:meaning", "search-keep-loaded", "search-warm"),
                    consumes=("gpu",),
                ),
            ),
            "kept.tables": (registry.Tables(names=("vector_docs", "vector_index"), schema=SCHEMA, file=FILE),),
            "kept.steps": (_steps,),
            "kept.models": DOWNLOADS,
            "kept.components": (COMPONENT,),
            "kept.caches": (
                {
                    "search-queries": registry.Cache(
                        "Search queries' vectors",
                        "each search's vector by meaning (a hash of its words, never the words): a search asked again skips "
                        "the model's second",
                        queries_path,
                        _forget_queries,
                    )
                },
            ),
        },
        services={
            components.SERVICE: tuple(components.condition(c) for c in CONDITIONS),
            "search": registry.Service(
                lambda db, query, where_sql, args, limit, exhaustive=False: _searched(
                    db, query, where_sql, args, limit, exhaustive
                )
            ),
            # Statistics' "made from them" (D261): only this module reads its tables (Q117)
            "statistics-counts": registry.Service(
                lambda db: [
                    {
                        "title": "Search by meaning",
                        "by": "vectors",
                        "count": db.execute("SELECT count(*) FROM vector_docs").fetchone()[0],
                    }
                ]
            ),
            "search-approximate": registry.Service(
                lambda db: buckets(db) > 0
            ),  # a first answer from the nearest buckets (Q213)
            "search-keep-loaded": registry.Service(
                _keep_loaded
            ),  # serve: its searches through a model kept loaded (D177)
            "search-warm": registry.Service(lambda: warm(_settings_now())),
            # a removed chat's data deleted (D266): the vectors of its messages and of its files alone, by this module
            "chat-erase": registry.Service(lambda db, chat, shas: _erase_chat(db, chat, shas)),
        },  # the search box focused
    )
)
