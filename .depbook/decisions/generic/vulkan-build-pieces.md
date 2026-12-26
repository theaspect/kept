+++
versions = ["1.4.363.0"]
scope = "tool"
status = "approved"
date = 2026-12-26
[accepted]
"OSV-2026-1137" = { reason = "glslc compiles only whisper.cpp's and llama.cpp's own shaders, once, at build time" }
[early]
"1.4.363.0" = "no registry gives its date; looked up: the 1.4.363.0 tags dated 2026-09-18, well past 14 days (Q229)"
+++
whisper.cpp's and llama.cpp's Vulkan backends (`GGML_VULKAN`), so they run on the RTX 3050 Ti through Vulkan,
without NVIDIA's CUDA toolkit. Built by the pinned vcpkg (commit `d7174ea7`), installed only under
`third_party/vcpkg/installed/`; at run time Windows' own `vulkan-1.dll` is used.

- The fuzzing crashes accepted: `glslc` only compiles the projects' own shader sources, once, at build time.
- **Approved 2026-12-14 (Q44).**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
