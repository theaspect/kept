"""Compare Windows OCR with vision models on a sample of the archive's pictures (Q72). Local only.

    python scripts\\compare_ocr.py [--count 40] [--seed 7]

Writes output/ocr-compare/index.html (git-ignored: it shows the archive's pictures): each picture beside what Windows
OCR read and what each vision model read, with a "right" box per reading and the totals at the top (kept in the
browser only). Pictures are re-encoded to plain BMP by Windows first (llama.cpp's own decoder then reads only a
trivial format). Each model runs once in llama-server on 127.0.0.1 with a random port and key, thinking off.
"""

import base64
import html
import json
import random
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tg_sync import archive, config, ocr, vision  # noqa: E402

MODELS = [
    ("Qwen3.5-0.8B", "Qwen3.5-0.8B-Q8_0.gguf", "Qwen3.5-0.8B-mmproj-F16.gguf"),
    ("Qwen3.5-4B", "Qwen3.5-4B-Q4_K_M.gguf", "Qwen3.5-4B-mmproj-F16.gguf"),
]
PROMPT = vision.PROMPT  # a strict format; loops cut by vision.clean_reading
SERVER = ROOT / "build" / "llama" / "bin" / "llama-server.exe"


def sample(db: sqlite3.Connection, count: int, seed: int) -> list[tuple[str, str, str]]:
    """(sha256, mime, Windows OCR text): about 60% with text Windows found, the rest any picture."""
    rows = db.execute(
        "SELECT DISTINCT m.sha256, m.mime, coalesce(t.text, '') FROM media m JOIN message_files f USING (sha256) "
        "LEFT JOIN media_text t ON t.sha256 = m.sha256 WHERE m.mime LIKE 'image/%' AND m.size > 20000 "
        "AND f.status = 'stored' AND f.role NOT LIKE '%sticker%' AND f.role NOT LIKE '%thumbnail%'").fetchall()
    rng = random.Random(seed)
    with_text = [r for r in rows if sum(ch.isalpha() for ch in r[2]) >= 20]
    rest = [r for r in rows if r not in with_text]
    chosen = rng.sample(with_text, min(len(with_text), count * 3 // 5))
    chosen += rng.sample(rest, min(len(rest), count - len(chosen)))
    return [tuple(r) for r in chosen]


def to_bmp(sources: list[Path], folder: Path) -> list[Path | None]:
    """Windows (GDI+) decodes each picture and writes a plain BMP; None where it cannot."""
    script = folder / "convert.ps1"
    targets = [folder / f"{i}.bmp" for i in range(len(sources))]
    lines = ["Add-Type -AssemblyName System.Drawing"]
    for source, target in zip(sources, targets):
        lines.append(f"try {{ $i = [System.Drawing.Image]::FromFile('{source}'); $i.Save('{target}', "
                     f"[System.Drawing.Imaging.ImageFormat]::Bmp); $i.Dispose() }} catch {{ }}")
    script.write_text("\n".join(lines), encoding="utf-8")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                   capture_output=True, timeout=600)
    return [t if t.exists() else None for t in targets]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def read_with(model: tuple[str, str, str], pictures: list[Path | None]) -> list[tuple[str, float]]:
    """(reading, seconds) per picture from one model in llama-server, started and stopped here."""
    name, weights, projector = model
    models = ROOT / "third_party" / "models"
    port, key = free_port(), secrets.token_urlsafe(16)
    command = [str(SERVER), "-m", str(models / weights), "--mmproj", str(models / projector), "--host", "127.0.0.1",
               "--port", str(port), "--api-key", key, "--no-webui", "--offline", "--jinja", "-c", "4096",
               "--image-max-tokens", "3072",  # layers placed by llama.cpp to fit the GPU (4 GB)  # a phone screenshot is ~2,550: never shrunk (llama.cpp#33969)
               "--chat-template-kwargs", json.dumps({"enable_thinking": False})]
    log = open(ROOT / "output" / "ocr-compare" / f"{name}.server.log", "wb")
    server = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    found = []
    try:
        base = f"http://127.0.0.1:{port}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost: never through a proxy
        for _ in range(240):  # the model loads
            try:
                opener.open(urllib.request.Request(base + "/health", headers={"Authorization": f"Bearer {key}"}),
                            timeout=2)
                break
            except OSError:
                if server.poll() is not None:
                    raise RuntimeError(f"{name}: llama-server stopped (see its log)")
                time.sleep(1)
        for i, picture in enumerate(pictures, 1):
            if picture is None:
                found.append(("(Windows could not decode it)", 0.0))
                continue
            data = base64.b64encode(picture.read_bytes()).decode()
            body = {"messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/bmp;base64,{data}"}},
                {"type": "text", "text": PROMPT}]}], **vision.SAMPLING}
            started = time.monotonic()
            request = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(body).encode(),
                                             headers={"Content-Type": "application/json",
                                                      "Authorization": f"Bearer {key}"})
            try:
                answer = json.loads(opener.open(request, timeout=600).read())
                raw = answer["choices"][0]["message"]["content"] or ""
                text, description, cut = vision.clean_reading(raw)
                text = (text or "(no text)") + (f"\n\nDescription: {description}" if description else "") + \
                    ("\n\n[loop cut]" if cut else "")
            except (OSError, KeyError, ValueError) as e:
                text = f"(failed: {e})"
            took = time.monotonic() - started
            found.append((text.strip(), took))
            print(f"{name}: {i}/{len(pictures)} in {took:.1f} s", flush=True)
    finally:
        server.terminate()
        server.wait(30)
        log.close()
    return found


def page(rows: list[dict], names: list[str]) -> str:
    head = "".join(f"<th>{html.escape(n)}</th>" for n in ["Picture", "Windows OCR", *names])
    body = []
    for i, row in enumerate(rows):
        cells = [f'<td><img src="data:{row["mime"]};base64,{row["picture"]}" loading="lazy"></td>']
        for engine, (text, took) in row["readings"].items():
            box = f'<label><input type="checkbox" data-engine="{html.escape(engine)}" data-row="{i}"> right</label>'
            when = f' · {took:.1f} s' if took else ""
            cells.append(f'<td><pre>{html.escape(text) or "<i>(nothing)</i>"}</pre>{box}<small>{when}</small></td>')
        body.append(f"<tr>{''.join(cells)}</tr>")
    return f"""<!doctype html><meta charset="utf-8"><title>OCR comparison</title>
<style>body{{font:14px system-ui;margin:16px}} table{{border-collapse:collapse}} td,th{{border:1px solid #ccc;
padding:6px;vertical-align:top;max-width:380px}} img{{max-width:360px;max-height:420px}} pre{{white-space:pre-wrap;
font:13px/1.35 system-ui;margin:0 0 6px}} #totals{{position:sticky;top:0;background:#fff;padding:8px 0}}</style>
<h1>OCR comparison: {len(rows)} pictures of the archive</h1>
<p>Tick <b>right</b> where a reading has the picture's text (small slips are fine; invented or missing lines are
not). The totals count as you tick; ticks stay in this browser only.</p><div id="totals"></div>
<table><tr>{head}</tr>{''.join(body)}</table>
<script>
const key = 'ocr-compare-ticks-' + document.title + {len(rows)} + '-v2';
const saved = JSON.parse(localStorage.getItem(key) || '{{}}');
const boxes = [...document.querySelectorAll('input[type=checkbox]')];
const total = () => {{
  const counts = {{}};
  boxes.forEach(b => {{ counts[b.dataset.engine] = (counts[b.dataset.engine] || 0) + (b.checked ? 1 : 0); }});
  document.getElementById('totals').textContent = Object.entries(counts).map(([e, n]) => `${{e}}: ${{n}} right`).join(' · ')
    + ' (of {len(rows)})';
}};
boxes.forEach(b => {{ const id = b.dataset.engine + '|' + b.dataset.row; b.checked = !!saved[id];
  b.addEventListener('change', () => {{ saved[id] = b.checked; localStorage.setItem(key, JSON.stringify(saved)); total(); }}); }});
total();
</script>"""


def main() -> int:
    args = sys.argv[1:]
    count = int(args[args.index("--count") + 1]) if "--count" in args else 40
    seed = int(args[args.index("--seed") + 1]) if "--seed" in args else 7
    only = args[args.index("--only") + 1].split(",") if "--only" in args else None  # e.g. --only Qwen3.5-0.8B
    models = [m for m in MODELS if only is None or m[0] in only]
    config.use_environment(production=True)
    out = ROOT / "output" / "ocr-compare"
    out.mkdir(parents=True, exist_ok=True)
    db = archive.connect_readonly()
    try:
        chosen = sample(db, count, seed)
        with tempfile.TemporaryDirectory(dir=out, prefix=".work-") as work:
            folder = Path(work)
            sources = []
            for i, (sha, mime, _) in enumerate(chosen):
                data = ocr._bytes_of(db, sha)
                path = folder / f"src{i}"
                path.write_bytes(data or b"")
                sources.append(path)
            pictures = to_bmp(sources, folder)
            readings = {model[0]: read_with(model, pictures) for model in models}
            rows = []
            for i, (sha, mime, windows) in enumerate(chosen):
                rows.append({"mime": mime, "picture": base64.b64encode(sources[i].read_bytes()).decode(),
                             "readings": {"Windows OCR": (windows, 0.0),
                                          **{name: readings[name][i] for name in readings}}})
    finally:
        db.close()
    temp = out / "index.html.tmp"  # a failed run never wipes the last page
    temp.write_text(page(rows, list(readings)), encoding="utf-8", errors="replace")
    temp.replace(out / "index.html")
    print(f"written {out / 'index.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
