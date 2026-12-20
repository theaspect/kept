"""ONNX Runtime through its C interface, with ctypes (Q163: Microsoft's CPU build, onnxruntime.dll 1.32.0, downloaded
on demand like a model and pinned by SHA-256; no Python package). It runs the face models (faces.py) on the
processor.

The C interface is a table of function pointers (`OrtApi`), fixed per API version: each function used here is called
by its place in that table, read from `onnxruntime_c_api.h` of 1.32.0 (API version 32). A later ORT keeps those
places (the table only grows at its end), so the pinned DLL and its successors answer the same.

**Telemetry off.** Microsoft's own builds send usage events to Microsoft (its 1DS uploader, over HTTPS) unless told
not to. `ORT_DISABLE_TELEMETRY=1` is set before the DLL loads, which keeps the uploader from ever starting, and
`DisableTelemetryEvents` is called on the environment too: faces never leave this PC, and neither does word of them.
"""

import ctypes
import os
import threading
from array import array
from collections.abc import Sequence
from ctypes import POINTER, c_char_p, c_int, c_int64, c_size_t, c_uint32, c_void_p, c_wchar_p
from pathlib import Path

API_VERSION = 32
LOG_ERROR = 3  # its warnings about a model file's layout are noise here
ENABLE_ALL = 99  # GraphOptimizationLevel: every optimisation
ARENA, MEM_DEFAULT = 1, 0  # OrtArenaAllocator, OrtMemTypeDefault
FLOAT = 1  # ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT

S = c_void_p  # OrtStatus*: NULL when the call succeeded
P = c_void_p
PP = POINTER(c_void_p)
# name: (place in OrtApi, result, arguments)
CALLS = {
    "GetErrorMessage": (2, c_char_p, (P,)),
    "CreateEnv": (3, S, (c_int, c_char_p, PP)),
    "DisableTelemetryEvents": (6, S, (P,)),
    "CreateSession": (7, S, (P, c_wchar_p, P, PP)),
    "Run": (9, S, (P, P, POINTER(c_char_p), PP, c_size_t, POINTER(c_char_p), c_size_t, PP)),
    "CreateSessionOptions": (10, S, (PP,)),
    "SetSessionGraphOptimizationLevel": (23, S, (P, c_int)),
    "SetIntraOpNumThreads": (24, S, (P, c_int)),
    "SetInterOpNumThreads": (25, S, (P, c_int)),
    "SessionGetInputCount": (30, S, (P, POINTER(c_size_t))),
    "SessionGetOutputCount": (31, S, (P, POINTER(c_size_t))),
    "SessionGetInputName": (36, S, (P, c_size_t, P, POINTER(c_char_p))),
    "SessionGetOutputName": (37, S, (P, c_size_t, P, POINTER(c_char_p))),
    "CreateTensorWithDataAsOrtValue": (49, S, (P, P, c_size_t, POINTER(c_int64), c_size_t, c_int, PP)),
    "GetTensorMutableData": (51, S, (P, PP)),
    "GetDimensionsCount": (61, S, (P, POINTER(c_size_t))),
    "GetDimensions": (62, S, (P, POINTER(c_int64), c_size_t)),
    "GetTensorShapeElementCount": (64, S, (P, POINTER(c_size_t))),
    "GetTensorTypeAndShape": (65, S, (P, PP)),
    "CreateCpuMemoryInfo": (69, S, (c_int, c_int, PP)),
    "AllocatorFree": (76, S, (P, P)),
    "GetAllocatorWithDefaultOptions": (78, S, (PP,)),
    "ReleaseEnv": (92, None, (P,)),
    "ReleaseStatus": (93, None, (P,)),
    "ReleaseMemoryInfo": (94, None, (P,)),
    "ReleaseSession": (95, None, (P,)),
    "ReleaseValue": (96, None, (P,)),
    "ReleaseTensorTypeAndShapeInfo": (99, None, (P,)),
    "ReleaseSessionOptions": (100, None, (P,)),
}


class OnnxError(Exception):
    pass


class _ApiBase(ctypes.Structure):
    _fields_ = [("GetApi", ctypes.CFUNCTYPE(c_void_p, c_uint32)), ("GetVersionString", ctypes.CFUNCTYPE(c_char_p))]


class Runtime:
    """onnxruntime.dll loaded once per process, its environment made with telemetry off."""

    _lock = threading.Lock()
    _loaded: "Runtime | None" = None

    def __init__(self, dll_path: Path) -> None:
        os.environ["ORT_DISABLE_TELEMETRY"] = "1"  # before the DLL starts: its uploader is never made
        self.dll = ctypes.CDLL(str(dll_path))
        self.dll.OrtGetApiBase.restype = POINTER(_ApiBase)
        base = self.dll.OrtGetApiBase().contents
        self.version = base.GetVersionString().decode()
        table = base.GetApi(API_VERSION)
        if not table:
            raise OnnxError(f"{dll_path.name} {self.version} does not offer API version {API_VERSION}")
        slots = ctypes.cast(table, POINTER(c_void_p))
        self.fn = {name: ctypes.CFUNCTYPE(result, *args)(slots[place]) for name, (place, result, args) in CALLS.items()}
        env = c_void_p()
        self.check(self.fn["CreateEnv"](LOG_ERROR, b"kept", ctypes.byref(env)))
        self.env = env
        self.check(self.fn["DisableTelemetryEvents"](env))
        info = c_void_p()
        self.check(self.fn["CreateCpuMemoryInfo"](ARENA, MEM_DEFAULT, ctypes.byref(info)))
        self.memory = info
        allocator = c_void_p()
        self.check(self.fn["GetAllocatorWithDefaultOptions"](ctypes.byref(allocator)))
        self.allocator = allocator

    @classmethod
    def load(cls, dll_path: Path) -> "Runtime":
        with cls._lock:
            if cls._loaded is None:
                cls._loaded = cls(dll_path)
            return cls._loaded

    def check(self, status: int | None) -> None:
        if not status:
            return
        message = self.fn["GetErrorMessage"](status).decode("utf-8", "replace")
        self.fn["ReleaseStatus"](status)
        raise OnnxError(message)


class Session:
    """One model, run on the processor with `threads` threads (0: ORT's own choice)."""

    def __init__(self, runtime: Runtime, model: Path, threads: int = 0) -> None:
        self.rt = runtime
        fn = runtime.fn
        options = c_void_p()
        runtime.check(fn["CreateSessionOptions"](ctypes.byref(options)))
        try:
            runtime.check(fn["SetSessionGraphOptimizationLevel"](options, ENABLE_ALL))
            runtime.check(fn["SetIntraOpNumThreads"](options, threads))
            runtime.check(fn["SetInterOpNumThreads"](options, 1))
            session = c_void_p()
            runtime.check(fn["CreateSession"](runtime.env, str(model), options, ctypes.byref(session)))
            self.session = session
        finally:
            fn["ReleaseSessionOptions"](options)
        self.inputs = self._names("SessionGetInputCount", "SessionGetInputName")
        self.outputs = self._names("SessionGetOutputCount", "SessionGetOutputName")

    def _names(self, count_call: str, name_call: str) -> list[str]:
        fn, rt = self.rt.fn, self.rt
        count = c_size_t()
        rt.check(fn[count_call](self.session, ctypes.byref(count)))
        names = []
        for i in range(count.value):
            name = c_char_p()
            rt.check(fn[name_call](self.session, i, rt.allocator, ctypes.byref(name)))
            if name.value is None:  # never: ORT fails the call rather than give no name
                raise OnnxError(f"{name_call} gave no name for {i}")
            names.append(name.value.decode())
            rt.check(fn["AllocatorFree"](rt.allocator, ctypes.cast(name, c_void_p)))
        return names

    def run(
        self, data: array, shape: tuple[int, ...], outputs: list[str] | None = None
    ) -> dict[str, tuple[tuple[int, ...], array]]:
        """The model on one float32 input of this shape: {output name: (its shape, its values as an array of float)}."""
        fn, rt = self.rt.fn, self.rt
        if data.typecode != "f" or len(data) != _product(shape):
            raise OnnxError(f"the input holds {len(data)} values, its shape {shape} needs {_product(shape)}")
        wanted = outputs or self.outputs
        address, _ = data.buffer_info()
        dims = (c_int64 * len(shape))(*shape)
        tensor = c_void_p()
        rt.check(
            fn["CreateTensorWithDataAsOrtValue"](
                rt.memory, address, len(data) * data.itemsize, dims, len(shape), FLOAT, ctypes.byref(tensor)
            )
        )
        results = (c_void_p * len(wanted))()
        try:
            in_names = (c_char_p * 1)(self.inputs[0].encode())
            out_names = (c_char_p * len(wanted))(*(n.encode() for n in wanted))
            inputs = (c_void_p * 1)(tensor)
            rt.check(fn["Run"](self.session, None, in_names, inputs, 1, out_names, len(wanted), results))
            return {name: self._read(value) for name, value in zip(wanted, results, strict=True)}
        finally:
            fn["ReleaseValue"](tensor)
            for value in results:
                if value:
                    fn["ReleaseValue"](value)

    def _read(self, value: int) -> tuple[tuple[int, ...], array]:
        fn, rt = self.rt.fn, self.rt
        info = c_void_p()
        rt.check(fn["GetTensorTypeAndShape"](value, ctypes.byref(info)))
        try:
            rank, count = c_size_t(), c_size_t()
            rt.check(fn["GetDimensionsCount"](info, ctypes.byref(rank)))
            dims = (c_int64 * rank.value)()
            rt.check(fn["GetDimensions"](info, dims, rank.value))
            rt.check(fn["GetTensorShapeElementCount"](info, ctypes.byref(count)))
        finally:
            fn["ReleaseTensorTypeAndShapeInfo"](info)
        where = c_void_p()
        rt.check(fn["GetTensorMutableData"](value, ctypes.byref(where)))
        values = array("f")
        values.frombytes(ctypes.string_at(where, count.value * 4))
        return tuple(dims), values

    def close(self) -> None:
        if self.session:
            self.rt.fn["ReleaseSession"](self.session)
            self.session = None


def _product(shape: Sequence[int]) -> int:
    total = 1
    for n in shape:
        total *= n
    return total
