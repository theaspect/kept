+++
repository = ""
registry = ""
feeds = []
publisher = "Khronos Group, Google (shaderc)"
license = "Apache-2.0 / BSD-3-Clause / MIT"
reviewed = "1.4.363.0"
checked = 2026-12-14
+++
The pieces that compile and load Vulkan compute shaders, as vcpkg ports:

| Port | Version | Upstream | License |
| --- | --- | --- | --- |
| vulkan-headers | 1.4.363.0 (tag dated 2026-09-18) | KhronosGroup/Vulkan-Headers, since 2018, 1.1k stars | Apache-2.0 / MIT |
| vulkan-loader | 1.4.363.0 | KhronosGroup/Vulkan-Loader | Apache-2.0 |
| shaderc (`glslc`) | 2026.2 | google/shaderc, since 2015, 2.2k stars | Apache-2.0 |
| glslang | 16.6.0 | KhronosGroup/glslang, 3.6k stars | BSD-3-Clause and others |
| spirv-tools | 1.4.363.0 | KhronosGroup/SPIRV-Tools | Apache-2.0 |
| spirv-headers | 1.4.363.0 | KhronosGroup/SPIRV-Headers | MIT-like (Khronos) |

- OSV (OSS-Fuzz): glslang 2 entries (2024), spirv-tools 10 (newest 2025-06), shaderc 8 (newest OSV-2026-1137, an
  invalid free in glslang's preprocessor, fixed upstream 2026-11-27, probably still in this version), vulkan-loader 1
  (2023). All are crashes on malformed shader input found by fuzzing.
- Pulls in nothing beyond the six.
