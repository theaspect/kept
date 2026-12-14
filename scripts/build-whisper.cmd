@echo off
rem Builds build\bin\whisper-cli.exe from third_party\whisper.cpp (tag v1.9.6, ALLOWLIST.md): the command-line tool
rem only, CPU only. The server (whisper-server) is never built: CVE-2026-150756 is in it.
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%" || exit /b 1

set "VSDEV=C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\Tools\VsDevCmd.bat"
if not exist "%VSDEV%" (echo VsDevCmd.bat not found: %VSDEV% & exit /b 1)
call "%VSDEV%" -arch=amd64 -host_arch=amd64 -no_logo || exit /b 1
set "CMAKE_DIR=C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\IDE\CommonExtensions\Microsoft\CMake"
set "PATH=%CMAKE_DIR%\CMake\bin;%CMAKE_DIR%\Ninja;%PATH%"

if not exist third_party\whisper.cpp\CMakeLists.txt (echo third_party\whisper.cpp missing: see ALLOWLIST.md & exit /b 1)
cmake -S third_party\whisper.cpp -B build\whisper -G Ninja -DCMAKE_BUILD_TYPE=Release ^
  -DBUILD_SHARED_LIBS=OFF -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_SERVER=OFF -DWHISPER_BUILD_EXAMPLES=ON ^
  -DWHISPER_CURL=OFF -DWHISPER_SDL2=OFF -DGGML_CUDA=OFF -DGGML_VULKAN=OFF -DGGML_NATIVE=ON || exit /b 1
cmake --build build\whisper --target whisper-cli || exit /b 1
if not exist build\bin mkdir build\bin
copy /y build\whisper\bin\whisper-cli.exe build\bin\whisper-cli.exe >nul || exit /b 1
echo built build\bin\whisper-cli.exe
popd
