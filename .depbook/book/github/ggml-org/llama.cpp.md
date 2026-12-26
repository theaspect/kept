+++
repository = "https://github.com/ggml-org/llama.cpp"
registry = ""
feeds = []
publisher = "ggml-org (Georgi Gerganov and team)"
license = "MIT"
reviewed = "b12870"
checked = 2026-12-15
+++
LLM and embedding inference in C and C++; a numbered `bNNNNN` tag per merge. Since 2023-03-10; 139,245 stars, 27,179
forks, hundreds of contributors (ggerganov 2,143 commits, ngxson 740, JohannesGaessler 414, CISC 411, slaren 362),
active (2026-12-15).

- `b12870`: commit `c2d2fc6a1066f773b57ff63d4aaec32132240186`, released 2026-11-30.
- **A build-time download:** with `LLAMA_BUILD_UI=OFF`, `LLAMA_USE_PREBUILT_UI` (on by default) still makes CMake
  download a prebuilt chat UI (`dist.tar.gz`, 2.7 MB, from Hugging Face `ggml-org/llama-ui`) into `llama-server`.
- OSV (by commit): none. **GitHub advisories:** 13; those of 2026 fixed before b12870: GHSA-3p4r-fq3f-q74v (GGUF
  `mem_size` overflow, high, b8146), GHSA-96jg-mvhq-q7q7 (GGUF tensor parsing, high, b7824), GHSA-8947-pfff-2f3c
  (llama-server out-of-bounds write, low, c78fb90); GHSA-j8rj-fmpv-wcxw (unauthenticated RCE in the RPC backend,
  critical, up to b7991, no patched version listed). The older ones (2024-2025: GGUF parsing, tokenizer, RPC) are
  fixed long before. Most concern malicious model files.
- Pulls in: `ggml` (in the tree), and for `llama-server` its vendored cpp-httplib and nlohmann/json.
