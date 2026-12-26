"""Pictures that look alike (Q34, D030): a fingerprint of each photo or video from Telegram's own tiny preview.

Every photo and video arrives with a `minithumbnail`: a 40x40 (or so) baseline JPEG, already in the archived message,
so nothing is downloaded. It is decoded here with the standard library alone (no Windows or browser decoder: this
must also run in Docker), shrunk to 9x8 brightness cells, and turned into a 64-bit difference hash: re-saved, resized
or recompressed copies of one picture get the same or a very close hash; different pictures differ in ~32 bits.

Fingerprints are derived data (`picture_fingerprints`), filled during sync and at viewer start. How close is a copy,
and how close is "similar, have a look", is configurable (`[duplicates]`).
"""

import json
import math
import sqlite3
import struct

from kept.store import items


def jpeg_size(head: bytes) -> tuple[int, int] | None:
    """(width, height) from a JPEG's frame header, without decoding it."""
    pos = 2
    while pos + 9 < len(head) and head[pos] == 0xFF:
        marker, length = head[pos + 1], struct.unpack(">H", head[pos + 2 : pos + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", head[pos + 5 : pos + 9])
            return width, height
        pos += 2 + length
    return None


ZIGZAG = [
    0,
    1,
    8,
    16,
    9,
    2,
    3,
    10,
    17,
    24,
    32,
    25,
    18,
    11,
    4,
    5,
    12,
    19,
    26,
    33,
    40,
    48,
    41,
    34,
    27,
    20,
    13,
    6,
    7,
    14,
    21,
    28,
    35,
    42,
    49,
    56,
    57,
    50,
    43,
    36,
    29,
    22,
    15,
    23,
    30,
    37,
    44,
    51,
    58,
    59,
    52,
    45,
    38,
    31,
    39,
    46,
    53,
    60,
    61,
    54,
    47,
    55,
    62,
    63,
]
COS = [
    [math.cos((2 * x + 1) * u * math.pi / 16) * (math.sqrt(0.5) if u == 0 else 1) for u in range(8)] for x in range(8)
]


def luma(data: bytes) -> tuple[int, int, list[list[float]]]:
    """(width, height, rows of brightness 0-255) of a baseline JPEG."""
    qt, huff, comps, pos, restart = {}, {}, [], 2, 0
    width = height = 0
    while pos < len(data):
        marker = data[pos + 1]
        pos += 2
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        length = data[pos] << 8 | data[pos + 1]
        seg = data[pos + 2 : pos + length]
        if marker == 0xDB:
            i = 0
            while i < len(seg):
                precision, tid = seg[i] >> 4, seg[i] & 15
                n = 128 if precision else 64
                vals = seg[i + 1 : i + 1 + n]
                qt[tid] = [vals[2 * k] << 8 | vals[2 * k + 1] for k in range(64)] if precision else list(vals)
                i += 1 + n
        elif marker in (0xC0, 0xC1):
            height, width = seg[1] << 8 | seg[2], seg[3] << 8 | seg[4]
            for k in range(seg[5]):
                cid, hv, tq = seg[6 + 3 * k : 9 + 3 * k]
                comps.append({"id": cid, "h": hv >> 4, "v": hv & 15, "tq": tq})
        elif marker == 0xC2:
            raise ValueError("progressive JPEG")
        elif marker == 0xC4:
            i = 0
            while i < len(seg):
                cls, tid = seg[i] >> 4, seg[i] & 15
                counts = seg[i + 1 : i + 17]
                symbols = seg[i + 17 : i + 17 + sum(counts)]
                table, code, k = {}, 0, 0
                for bits in range(1, 17):
                    for _ in range(counts[bits - 1]):
                        table[(bits, code)] = symbols[k]
                        code += 1
                        k += 1
                    code <<= 1
                huff[(cls, tid)] = table
                i += 17 + sum(counts)
        elif marker == 0xDD:
            restart = seg[0] << 8 | seg[1]
        elif marker == 0xDA:
            for k in range(seg[0]):
                cid, tables = seg[1 + 2 * k], seg[2 + 2 * k]
                comp = next(c for c in comps if c["id"] == cid)
                comp["dc"], comp["ac"] = tables >> 4, tables & 15
            pos += length
            return width, height, _scan(data, pos, width, height, comps, qt, huff, restart)
        pos += length
    raise ValueError("no image data")


def _scan(
    data: bytes,
    pos: int,
    width: int,
    height: int,
    comps: list[dict[str, int]],
    qt: dict[int, list[int]],
    huff: dict[tuple[int, int], dict[tuple[int, int], int]],
    restart: int,
) -> list[list[float]]:
    # entropy-coded bytes: unstuff FF00, stop at a non-RST marker
    raw = bytearray()
    while pos < len(data):
        b = data[pos]
        if b == 0xFF:
            nxt = data[pos + 1]
            if nxt == 0:
                raw.append(0xFF)
                pos += 2
                continue
            if 0xD0 <= nxt <= 0xD7:
                raw += b"\xff" + bytes([nxt])  # keep as a sentinel for restarts
                pos += 2
                continue
            break
        raw.append(b)
        pos += 1
    bits = {"pos": 0}

    def bit() -> int:
        p = bits["pos"]
        byte = raw[p >> 3] if (p >> 3) < len(raw) else 0
        bits["pos"] = p + 1
        return (byte >> (7 - (p & 7))) & 1

    def decode(table: dict[tuple[int, int], int]) -> int:
        code = 0
        for length in range(1, 17):
            code = code << 1 | bit()
            if (length, code) in table:
                return table[(length, code)]
        raise ValueError("bad Huffman code")

    def receive(s: int) -> int:
        v = 0
        for _ in range(s):
            v = v << 1 | bit()
        return v - (1 << s) + 1 if s and v < (1 << (s - 1)) else v

    hmax, vmax = max(c["h"] for c in comps), max(c["v"] for c in comps)
    mcux, mcuy = -(-width // (8 * hmax)), -(-height // (8 * vmax))
    y_comp = comps[0]
    plane_w, plane_h = mcux * y_comp["h"] * 8, mcuy * y_comp["v"] * 8
    plane = [[0.0] * plane_w for _ in range(plane_h)]
    pred = {c["id"]: 0 for c in comps}
    for m in range(mcux * mcuy):
        if restart and m and m % restart == 0:  # skip to the byte after the RST marker
            p = (bits["pos"] + 7) >> 3
            while p + 1 < len(raw) and not (raw[p] == 0xFF and 0xD0 <= raw[p + 1] <= 0xD7):
                p += 1
            bits["pos"] = (p + 2) * 8
            pred = {c["id"]: 0 for c in comps}
        mx, my = m % mcux, m // mcux
        for c in comps:
            for by in range(c["v"]):
                for bx in range(c["h"]):
                    coef = [0] * 64
                    s = decode(huff[(0, c["dc"])])
                    pred[c["id"]] += receive(s)
                    coef[0] = pred[c["id"]]
                    k = 1
                    while k < 64:
                        rs = decode(huff[(1, c["ac"])])
                        r, s = rs >> 4, rs & 15
                        if s == 0:
                            if r != 15:
                                break
                            k += 16
                            continue
                        k += r
                        coef[ZIGZAG[k]] = receive(s)
                        k += 1
                    if c is not y_comp:
                        continue
                    q = qt[c["tq"]]
                    block = [coef[ZIGZAG[i]] * q[i] for i in range(64)]  # natural order, dequantized
                    nat = [0.0] * 64
                    for i in range(64):
                        nat[ZIGZAG[i]] = block[i]
                    x0, y0 = (mx * c["h"] + bx) * 8, (my * c["v"] + by) * 8
                    for y in range(8):
                        for x in range(8):
                            total = 0.0
                            for v in range(8):
                                cv = COS[y][v]
                                row = v * 8
                                for u in range(8):
                                    if nat[row + u]:
                                        total += cv * COS[x][u] * nat[row + u]
                            plane[y0 + y][x0 + x] = max(0.0, min(255.0, total / 4 + 128))
    return [row[:width] for row in plane[:height]]


def fingerprint(rows: list[list[float]], size: int = 8) -> int:
    """64-bit difference hash: is each cell of a 9x8 shrink brighter than its right neighbour?"""
    h, w = len(rows), len(rows[0])
    cells = []
    for gy in range(size):
        line = []
        for gx in range(size + 1):
            y0, y1 = gy * h // size, max(gy * h // size + 1, (gy + 1) * h // size)
            x0, x1 = gx * w // (size + 1), max(gx * w // (size + 1) + 1, (gx + 1) * w // (size + 1))
            vals = [rows[y][x] for y in range(y0, y1) for x in range(x0, x1)]
            line.append(sum(vals) / len(vals))
        cells.append(line)
    value = 0
    for gy in range(size):
        for gx in range(size):
            value = value << 1 | (cells[gy][gx] > cells[gy][gx + 1])
    return value


PREVIEWED = ("photo", "video", "animation", "text")  # the kinds with a picture to fingerprint (text: its preview's)


def fill_missing(db: sqlite3.Connection, chat_id: int | None = None) -> int:
    """Fingerprint every photo and video whose newest version has none yet. Returns how many. The caller commits."""
    where = " AND l.chat_id = ?" if chat_id is not None else ""
    marks = ",".join("?" * len(PREVIEWED))
    rows = db.execute(
        f"SELECT l.chat_id, l.message_id, l.version_no, l.raw FROM latest_versions l "
        f"JOIN message_facts x ON x.chat_id = l.chat_id AND x.message_id = l.message_id "
        f"LEFT JOIN picture_fingerprints p ON p.chat_id = l.chat_id AND p.message_id = l.message_id "
        f"WHERE x.kind IN ({marks}) AND (p.message_id IS NULL OR p.version_no != l.version_no)"
        f"{where}",
        (*PREVIEWED, *([chat_id] if chat_id is not None else [])),
    ).fetchall()
    done = 0
    for chat, message_id, version_no, raw in rows:
        found = items.picture_preview(json.loads(raw))
        value, aspect = None, None
        if found:
            try:
                width, height, cells = luma(found[0])
                value, aspect = fingerprint(cells), found[1]
            except (ValueError, IndexError, KeyError):  # a preview this decoder cannot read: no fingerprint
                pass
        db.execute(
            "INSERT INTO picture_fingerprints (chat_id, message_id, version_no, fingerprint, aspect) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (chat_id, message_id) DO UPDATE SET version_no = "
            "excluded.version_no, fingerprint = excluded.fingerprint, aspect = excluded.aspect",
            (chat, message_id, version_no, None if value is None else value - (1 << 63), aspect),
        )
        done += 1
    return done


def load(db: sqlite3.Connection, chat_id: int, message_ids: list[int] | None = None) -> dict[int, tuple[int, float]]:
    """message id -> (fingerprint, aspect ratio) for the chat's pictures that have one; `message_ids`: of those
    alone (a page's: the whole chat's took 34 ms a chat, 2026-12-20)."""
    if message_ids is None:
        return {
            m: (f + (1 << 63), a)
            for m, f, a in db.execute(
                "SELECT message_id, fingerprint, aspect FROM picture_fingerprints WHERE chat_id = ? AND fingerprint IS NOT "
                "NULL",
                (chat_id,),
            )
        }
    found: dict[int, tuple[int, float]] = {}
    for start in range(0, len(message_ids), 500):
        part = message_ids[start : start + 500]
        found |= {
            m: (f + (1 << 63), a)
            for m, f, a in db.execute(
                f"SELECT message_id, fingerprint, aspect FROM picture_fingerprints WHERE chat_id = ? AND message_id IN "
                f"({','.join('?' * len(part))}) AND fingerprint IS NOT NULL",
                (chat_id, *part),
            )
        }
    return found


_pairs: dict[tuple, tuple[tuple, list[tuple[int, int, int]]]] = {}


def chat_pairs(
    db: sqlite3.Connection, chat_id: int, within: int, aspect_tolerance: float
) -> list[tuple[int, int, int]]:
    """close_pairs of the chat's pictures, kept until its fingerprints change: a sync's new messages without
    pictures made the page find them again each time (0.9 s for 12,303 pictures, 2026-12-17)."""
    from kept.store import archive

    stamp = tuple(
        db.execute(
            "SELECT count(*), total(fingerprint), max(rowid) FROM picture_fingerprints WHERE chat_id = ?", (chat_id,)
        ).fetchone()
    )
    key = (str(archive.path()), chat_id, within, aspect_tolerance)
    held = _pairs.get(key)
    if held is not None and held[0] == stamp:
        return held[1]
    found = close_pairs(load(db, chat_id), within, aspect_tolerance)
    _pairs[key] = (stamp, found)
    return found


def distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def close_pairs(
    found: dict[int, tuple[int, float]], within: int, aspect_tolerance: float
) -> list[tuple[int, int, int]]:
    """(older id, newer id, distance) of pictures at most `within` bits apart and of the same shape, in id order.
    Pigeonhole: two prints at most `within` bits apart agree on one of `within + 1` slices, or differ by one bit on
    one of `within // 2 + 1` slices. The first, for small distances (slices of 14 bits or more: few prints share
    one); the second beyond, each print looking up its slices and their one-bit flips. Exact slices alone compared
    1.25 million candidates for 858 pairs among 12,303 pictures at distance 6 (5.3 s, 2026-12-17)."""
    if within < 0:
        return []
    exact = 64 // (within + 1) >= 14
    slices = within + 1 if exact else within // 2 + 1
    bounds = [64 * k // slices for k in range(slices + 1)]
    shifts = bounds[:-1]
    masks = [(1 << (bounds[k + 1] - bounds[k])) - 1 for k in range(slices)]
    flips = [(0,) if exact else (0, *(1 << bit for bit in range(bounds[k + 1] - bounds[k]))) for k in range(slices)]
    index: list[dict[int, list[int]]] = [{} for _ in range(slices)]
    for m, (f, _) in found.items():
        for k in range(slices):
            index[k].setdefault((f >> shifts[k]) & masks[k], []).append(m)
    candidates: set[tuple[int, int]] = set()
    for m, (f, _) in found.items():
        for k in range(slices):
            part, table = (f >> shifts[k]) & masks[k], index[k]
            for flip in flips[k]:
                hit = table.get(part ^ flip)
                if hit is not None:
                    for other in hit:
                        if other > m:
                            candidates.add((m, other))
    pairs = []
    for a, b in sorted(candidates):
        (fa, ra), (fb, rb) = found[a], found[b]
        d = (fa ^ fb).bit_count()
        if d <= within and abs(ra - rb) <= aspect_tolerance * max(ra, rb):
            pairs.append((a, b, d))
    return pairs
