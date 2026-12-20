"""Faces in a picture (D144): found by YuNet, each turned upright on its eyes, nose and mouth and made into a
fingerprint by SFace, both run by ONNX Runtime on the processor (onnx.py). The picture is decoded by Windows'
own decoders (win_ocr.dll's `wo_pixels`), so no decoder of a third party ever parses a file from a chat.

What comes out of a picture: its size as decoded and, for each face, where it is (fractions of the picture: a
box and five points), how sure the detector is, and its fingerprint: 128 numbers of length one, so two faces'
likeness is their dot product (the cosine; SFace's own threshold for "one person" is 0.363).

The arithmetic follows OpenCV's FaceDetectorYN (the 2023 output layout, which the 2026 model keeps) and
FaceRecognizerSF (alignCrop, feature): the same numbers, without OpenCV.
"""

import ctypes
import math
from array import array
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from kept.core import config

STRIDES = (8, 16, 32)
SCORE = 0.9  # OpenCV's default: a face the detector is this sure of
OVERLAP = 0.3  # two boxes overlapping more than this are one face (non-maximum suppression)
SIDE = 112  # SFace's input: a face 112 px square
# Where SFace wants the right eye, the left eye, the nose tip and the mouth's corners, in its 112 px square
REFERENCE = ((38.2946, 51.6963), (73.5318, 51.5014), (56.0252, 71.7366), (41.5493, 92.3655), (70.7299, 92.2041))
WO_OK, WO_BUFFER_TOO_SMALL = 0, -4


class Unavailable(Exception):
    """Faces cannot be found here: the reason, and what fixes it."""


@dataclass(frozen=True)
class Face:
    box: tuple[float, float, float, float]  # x, y, width, height: fractions of the picture
    points: tuple[float, ...]  # the five points, x and y each: fractions of the picture
    score: float
    fingerprint: bytes  # 128 float32 of length one


class Decoder:
    """Pictures to pixels through win_ocr.dll (Windows' decoders, EXIF orientation applied)."""

    DLL_PATH = config.BIN_DIR / "win_ocr.dll"

    def __init__(self) -> None:
        if not self.DLL_PATH.exists():
            raise Unavailable(f"the picture decoder {self.DLL_PATH.name} is not built (scripts\\build-win-ocr.cmd)")
        self.dll = ctypes.CDLL(str(self.DLL_PATH))
        if not hasattr(self.dll, "wo_pixels"):
            raise Unavailable(
                f"{self.DLL_PATH.name} is older than the faces step: build it again (scripts\\build-win-ocr.cmd)"
            )
        self.dll.wo_pixels.restype = self.dll.wo_planes.restype = self.dll.wo_warp.restype = ctypes.c_int32
        self.dll.wo_pixels.argtypes = [
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_uint32),
        ]
        self.dll.wo_planes.argtypes = [
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
        ]
        self.dll.wo_warp.argtypes = [
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_uint32,
            ctypes.c_void_p,
        ]

    def pixels(self, data: bytes, max_side: int) -> tuple[int, int, bytes]:
        """(width, height, B G R bytes top-down) of a picture, its longer side at most `max_side`."""
        width, height = ctypes.c_uint32(), ctypes.c_uint32()
        out = ctypes.create_string_buffer(max_side * max_side * 3)
        code = self.dll.wo_pixels(data, len(data), max_side, out, len(out), ctypes.byref(width), ctypes.byref(height))
        if code != WO_OK:
            raise ValueError(f"Windows cannot decode this picture (code {code})")
        return width.value, height.value, out.raw[: width.value * height.value * 3]

    def planes(self, bgr: bytes, width: int, height: int, pad_width: int, pad_height: int) -> array:
        """The detector's input: B, G and R planes of float32 (0-255), each padded with zeros right and below."""
        out = array("f", bytes(4 * 3 * pad_width * pad_height))
        if self.dll.wo_planes(bgr, width, height, pad_width, pad_height, out.buffer_info()[0]) != WO_OK:
            raise ValueError("the picture does not fit its padding")
        return out

    def aligned(self, bgr: bytes, width: int, height: int, points: list[float]) -> array:
        """SFace's input: the face carried onto its reference points (similarity), 112 px square, bilinear, as R, G,
        B planes of float32 (OpenCV's FaceRecognizerSF swaps B and R)."""
        matrix = (ctypes.c_double * 6)(*inverse(*similarity([(points[2 * i], points[2 * i + 1]) for i in range(5)])))
        out = array("f", bytes(4 * 3 * SIDE * SIDE))
        if self.dll.wo_warp(bgr, width, height, matrix, SIDE, out.buffer_info()[0]) != WO_OK:
            raise ValueError("the face cannot be aligned")
        return out


def decode(
    outputs: dict[str, tuple[tuple[int, ...], array]], pad_width: int, pad_height: int, score: float = SCORE
) -> list[tuple]:
    """The detector's answer as faces: (score, x, y, w, h, [ten point coordinates]) in pixels of the padded input."""
    found: list[tuple] = []
    floor = score * score
    for stride in STRIDES:
        cols = pad_width // stride
        cls, obj = outputs[f"cls_{stride}"][1], outputs[f"obj_{stride}"][1]
        bbox, kps = outputs[f"bbox_{stride}"][1], outputs[f"kps_{stride}"][1]
        for idx, (c_score, o_score) in enumerate(zip(cls, obj, strict=True)):
            c_score, o_score = min(max(c_score, 0.0), 1.0), min(max(o_score, 0.0), 1.0)
            if c_score * o_score < floor:
                continue
            r, c = divmod(idx, cols)
            cx, cy = (c + bbox[idx * 4]) * stride, (r + bbox[idx * 4 + 1]) * stride
            w, h = math.exp(bbox[idx * 4 + 2]) * stride, math.exp(bbox[idx * 4 + 3]) * stride
            points: list[float] = []
            for n in range(5):
                points += [(kps[idx * 10 + 2 * n] + c) * stride, (kps[idx * 10 + 2 * n + 1] + r) * stride]
            found.append((math.sqrt(c_score * o_score), cx - w / 2, cy - h / 2, w, h, points))
    return suppress(found)


def overlap(a: tuple, b: tuple) -> float:
    """Intersection over union of two (score, x, y, w, h, ...) boxes."""
    x1, y1 = max(a[1], b[1]), max(a[2], b[2])
    x2, y2 = min(a[1] + a[3], b[1] + b[3]), min(a[2] + a[4], b[2] + b[4])
    common = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = a[3] * a[4] + b[3] * b[4] - common
    return common / union if union > 0 else 0.0


def suppress(faces: list[tuple], limit: float = OVERLAP) -> list[tuple]:
    """The surest of each set of overlapping boxes (non-maximum suppression)."""
    kept: list[tuple] = []
    for face in sorted(faces, key=lambda f: -f[0]):
        if all(overlap(face, k) <= limit for k in kept):
            kept.append(face)
    return kept


def similarity(
    source: list[tuple[float, float]], target: Sequence[tuple[float, float]] = REFERENCE
) -> tuple[float, float, float, float]:
    """The rotation, scale and shift that best carries the points `source` onto `target` (least squares, no
    mirroring): (p, q, tx, ty) of x' = p x - q y + tx, y' = q x + p y + ty."""
    n = len(source)
    sx, sy = sum(p[0] for p in source) / n, sum(p[1] for p in source) / n
    dx, dy = sum(p[0] for p in target) / n, sum(p[1] for p in target) / n
    dot = cross = spread = 0.0
    for (ax, ay), (bx, by) in zip(source, target, strict=True):
        ax, ay, bx, by = ax - sx, ay - sy, bx - dx, by - dy
        dot += ax * bx + ay * by
        cross += ax * by - ay * bx
        spread += ax * ax + ay * ay
    if spread == 0:
        raise ValueError("the face's points coincide")
    p, q = dot / spread, cross / spread
    return p, q, dx - (p * sx - q * sy), dy - (q * sx + p * sy)


def inverse(p: float, q: float, tx: float, ty: float) -> tuple[float, ...]:
    """The similarity's inverse as (a, b, c, d, e, f): from the square back into the picture, x = a u + b v + c,
    y = d u + e v + f."""
    norm = p * p + q * q
    a, b, d, e = p / norm, q / norm, -q / norm, p / norm
    return a, b, -(a * tx + b * ty), d, e, -(d * tx + e * ty)


def unit(values: Sequence[float]) -> array:
    """A vector scaled to length one."""
    length = math.sqrt(sum(v * v for v in values)) or 1.0
    return array("f", (v / length for v in values))


class Engine:
    """YuNet and SFace on ONNX Runtime; `faces(data)` for one picture."""

    name = "yunet-sface"
    version = "1"  # the models, the decoded size and the thresholds: a change finds the faces again

    def __init__(
        self,
        runtime_dll: Path,
        detector: Path,
        recognizer: Path,
        threads: int = 0,
        max_side: int = 1280,
        min_face: int = 40,
    ) -> None:
        from kept.steps import onnx

        for path in (runtime_dll, detector, recognizer):
            if not path.exists():
                raise Unavailable(f"{path.name} is not downloaded (Settings > Data and models: Faces)")
        self.decoder = Decoder()
        try:
            runtime = onnx.Runtime.load(runtime_dll)
            self.detector = onnx.Session(runtime, detector, threads)
            self.recognizer = onnx.Session(runtime, recognizer, threads)
        except (OSError, onnx.OnnxError) as e:
            raise Unavailable(
                f"ONNX Runtime cannot start: {e} (it needs the Visual C++ runtime, "
                f"https://aka.ms/vs/17/release/vc_redist.x64.exe)"
            ) from None
        self.max_side, self.min_face = max_side, min_face

    def faces(self, data: bytes) -> tuple[int, int, list[Face]]:
        """(width, height as decoded, the faces) of one picture."""
        width, height, bgr = self.decoder.pixels(data, self.max_side)
        pad_width, pad_height = -(-width // 32) * 32, -(-height // 32) * 32
        outputs = self.detector.run(
            self.decoder.planes(bgr, width, height, pad_width, pad_height), (1, 3, pad_height, pad_width)
        )
        found: list[Face] = []
        for score, x, y, w, h, points in decode(outputs, pad_width, pad_height):
            if min(w, h) < self.min_face:
                continue
            fingerprint = self.recognizer.run(self.decoder.aligned(bgr, width, height, points), (1, 3, SIDE, SIDE))
            vector = unit(next(iter(fingerprint.values()))[1])
            x, y = max(0.0, x), max(0.0, y)
            w, h = min(w, width - x), min(h, height - y)
            found.append(
                Face(
                    (x / width, y / height, w / width, h / height),
                    tuple(v / (width if i % 2 == 0 else height) for i, v in enumerate(points)),
                    round(score, 4),
                    vector.tobytes(),
                )
            )
        return width, height, found

    def close(self) -> None:
        self.detector.close()
        self.recognizer.close()
