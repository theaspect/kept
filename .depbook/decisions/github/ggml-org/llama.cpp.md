+++
versions = ["b12870"]
scope = "tool"
status = "approved"
date = 2026-12-26
[accepted]
"GHSA-j8rj-fmpv-wcxw" = { reason = "GGML_RPC stays off: the RPC backend is never built" }
"GHSA-96jg-mvhq-q7q7" = { reason = "not affected: fixed in b7824, we use b12870; depbook can't compare b-number tags (Q229)" }
"CVE-2026-155920" = { reason = "in the RPC backend (ggml-rpc); GGML_RPC stays off, it is never built" }
"CVE-2026-158483" = { reason = "in the RPC backend (ggml-rpc); GGML_RPC stays off, it is never built" }
"GHSA-8947-pfff-2f3c" = { reason = "not affected: its fix c78fb90 is 3,962 commits before b12870 (GitHub compare, Q240)" }
"GHSA-vgg9-87g3-85w8" = { reason = "not affected: its fix 26a48ad is 7,016 commits before b12870 (GitHub compare, Q240)" }
"GHSA-g4cc-763q-h9h6" = { reason = "not affected: its fix c33fe8b8 is 7,221 commits before b12870 (GitHub compare, Q240)" }
+++
Embeddings for search by meaning (D053), and pictures read by the vision models: `llama.dll` through `ctypes`,
`llama-embedding`, `llama-server` (started with `--no-webui`), `llama-mtmd-cli`; one pinned build for all.

- Built with `-DLLAMA_USE_PREBUILT_UI=OFF` (the UI download was found and removed on 2026-12-15), `LLAMA_CURL` off,
  `GGML_RPC` off. A new pin: check its CMake for other build-time downloads (`file(DOWNLOAD`, `FetchContent`) first.
- GHSA-j8rj-fmpv-wcxw excluded: the RPC backend is never built. Only models pinned by SHA-256 are loaded.
- The `ctypes` binding follows `llama.h` of this exact tag (structs by value): every upgrade re-checks it.
- **Approved 2026-12-15 (Q55).**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
