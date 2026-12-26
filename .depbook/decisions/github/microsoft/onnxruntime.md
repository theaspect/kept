+++
versions = ["[1.32.0, 1.33)"]
scope = "build"
status = "approved"
date = 2026-12-26
+++
Runs the face models (the People feature, D144) on the processor through its C interface with `ctypes`. Only
`onnxruntime.dll` is used, downloaded on demand like a model (D074), never packed.

- Telemetry off: kept sets `ORT_DISABLE_TELEMETRY=1` before the DLL loads and calls `DisableTelemetryEvents`
  (`steps/onnx.py`). A PC without the Visual C++ runtime gets a health warning.
- A later patch in the range gets the age, OSV and telemetry checks; its C API table keeps the places used (it only grows).
- **Approved 2026-12-20 (Q163, "approve").**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
