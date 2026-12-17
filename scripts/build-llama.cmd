@echo off
rem Builds llama.cpp from third_party\llama.cpp (tag b12870, ALLOWLIST.md, D053) for search by meaning:
rem   llama.dll and the ggml DLLs  (mode "load": loaded into the viewer through ctypes)
rem   llama-embedding.exe          (mode "cli")
rem   llama-server.exe             (mode "server": started by us on 127.0.0.1 only)
rem   llama-mtmd-cli.exe           (pictures: text and a description through a vision model, Q72)
rem with Vulkan (the RTX 3050 Ti) and the CPU backend. The RPC backend stays off (GGML_RPC, GHSA-j8rj-fmpv-wcxw), no
rem HTTPS (LLAMA_OPENSSL off: the tools download nothing), no web UI (LLAMA_USE_PREBUILT_UI off too: by default the build
rem fetches a prebuilt UI from Hugging Face, an unapproved download). Output: build\llama\bin\ (DLLs beside the tools).
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%" || exit /b 1

set "VSDEV=C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\Tools\VsDevCmd.bat"
if not exist "%VSDEV%" (echo VsDevCmd.bat not found: %VSDEV% & exit /b 1)
call "%VSDEV%" -arch=amd64 -host_arch=amd64 -no_logo || exit /b 1
set "CMAKE_DIR=C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\IDE\CommonExtensions\Microsoft\CMake"
set "PATH=%CMAKE_DIR%\CMake\bin;%CMAKE_DIR%\Ninja;%PATH%"

if not exist third_party\llama.cpp\CMakeLists.txt (echo third_party\llama.cpp missing: see ALLOWLIST.md & exit /b 1)
set "VK=%ROOT%\third_party\vcpkg\installed\x64-windows"
if not exist "%VK%\lib\vulkan-1.lib" (echo Vulkan build pieces missing: run scripts\build-whisper.cmd vulkan first & exit /b 1)

cmake -S third_party\llama.cpp -B build\llama -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=ON ^
  -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=ON -DLLAMA_BUILD_TOOLS=ON -DLLAMA_BUILD_SERVER=ON ^
  -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF -DLLAMA_BUILD_APP=OFF -DLLAMA_OPENSSL=OFF -DGGML_RPC=OFF -DGGML_CUDA=OFF -DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON -DGGML_BMI2=ON ^
  -DGGML_VULKAN=ON -DCMAKE_PREFIX_PATH="%VK%" -DVulkan_INCLUDE_DIR="%VK%\include" ^
  -DVulkan_LIBRARY="%VK%\lib\vulkan-1.lib" -DVulkan_GLSLC_EXECUTABLE="%VK%\tools\shaderc\glslc.exe" || exit /b 1
cmake --build build\llama --target llama llama-embedding llama-server llama-mtmd-cli || exit /b 1
echo built build\llama\bin\ (llama.dll, llama-embedding.exe, llama-server.exe, llama-mtmd-cli.exe; runs on the drivers' own vulkan-1.dll)
popd
