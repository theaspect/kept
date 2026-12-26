+++
repository = "https://github.com/microsoft/onnxruntime"
registry = "https://www.nuget.org/packages/Microsoft.ML.OnnxRuntime"
feeds = []
publisher = "Microsoft"
license = "MIT"
reviewed = "v1.32.0"
checked = 2026-12-20
+++
Runs ONNX models. Since 2018-11, active, about 1,060 contributors; NuGet 23.7 million downloads (2026-12-20). GitHub's
API reported 227 stars, which cannot be right: unreliable.

- v1.32.0 released 2026-11-13. `onnxruntime-win-x64-1.32.0.zip`, 96,945,131 bytes, SHA-256
  `aaa1d04fcf86bd31e84b90bc0cbde80e632bd0720dcc5d8ba05c4fe45c09d127` (GitHub's digest). Inside `lib/onnxruntime.dll`,
  20,602,168 bytes, SHA-256 `348c3d29d6995eee37e3451825eaddb7ea7400be3afda6ca2286b12bc775f042`, Authenticode-signed by
  Microsoft Corporation.
- **Telemetry:** Microsoft's official builds send usage events (the 1DS SDK over HTTPS), on by default (`Privacy.md`);
  `ORT_DISABLE_TELEMETRY=1` before loading, or `DisableTelemetryEvents`, turns it off.
- OSV (2026-12-20): none for 1.32.0 (PyPI, NuGet), never one. Bundled: ONNX 1.23.2, protobuf 33.6, flatbuffers
  23.5.26, re2 2024-07-02: none. ONNX's 30 older advisories are fixed by 1.22.0, several about malicious models.
- Imports Windows' DLLs and the Visual C++ runtime (MSVCP140, MSVCP140_1, VCRUNTIME140, VCRUNTIME140_1).
