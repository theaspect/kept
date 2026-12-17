@echo off
rem Builds whisper-cli from third_party\whisper.cpp (tag v1.9.6, ALLOWLIST.md): the command-line tool only. The server
rem (whisper-server) is never built: CVE-2026-150756 is in it.
rem   build-whisper.cmd          -> build\bin\whisper-cli.exe         (CPU)
rem   build-whisper.cmd vulkan   -> build\bin\whisper-cli-vulkan.exe  (GPU through Vulkan; its build pieces come from
rem                                 the pinned vcpkg: vulkan-headers, vulkan-loader, shaderc, ALLOWLIST.md, Q44)
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%" || exit /b 1

set "VSDEV=C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\Tools\VsDevCmd.bat"
if not exist "%VSDEV%" (echo VsDevCmd.bat not found: %VSDEV% & exit /b 1)
call "%VSDEV%" -arch=amd64 -host_arch=amd64 -no_logo || exit /b 1
set "CMAKE_DIR=C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\IDE\CommonExtensions\Microsoft\CMake"
set "PATH=%CMAKE_DIR%\CMake\bin;%CMAKE_DIR%\Ninja;%PATH%"

if not exist third_party\whisper.cpp\CMakeLists.txt (echo third_party\whisper.cpp missing: see ALLOWLIST.md & exit /b 1)
set "COMMON=-G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_SERVER=OFF -DWHISPER_BUILD_EXAMPLES=ON -DWHISPER_CURL=OFF -DWHISPER_SDL2=OFF -DGGML_CUDA=OFF -DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON -DGGML_BMI2=ON"
if not exist build\bin mkdir build\bin

if /i "%~1"=="vulkan" goto vulkan

cmake -S third_party\whisper.cpp -B build\whisper %COMMON% -DGGML_VULKAN=OFF || exit /b 1
cmake --build build\whisper --target whisper-cli || exit /b 1
copy /y build\whisper\bin\whisper-cli.exe build\bin\whisper-cli.exe >nul || exit /b 1
echo built build\bin\whisper-cli.exe
popd
exit /b 0

:vulkan
set "VCPKG=%ROOT%\third_party\vcpkg\vcpkg.exe"
if not exist "%VCPKG%" (echo Missing %VCPKG%: see the architecture spec & exit /b 1)
set "VCPKG_DISABLE_METRICS=1"
set "VCPKG_ROOT=%ROOT%\third_party\vcpkg"
echo === vcpkg: vulkan-headers, vulkan-loader, shaderc
"%VCPKG%" install vulkan-headers:x64-windows vulkan-loader:x64-windows shaderc:x64-windows --classic --disable-metrics || exit /b 1
set "VK=%ROOT%\third_party\vcpkg\installed\x64-windows"
echo === whisper-cli with Vulkan
cmake -S third_party\whisper.cpp -B build\whisper-vulkan %COMMON% -DGGML_VULKAN=ON -DCMAKE_PREFIX_PATH="%VK%" ^
  -DVulkan_INCLUDE_DIR="%VK%\include" -DVulkan_LIBRARY="%VK%\lib\vulkan-1.lib" ^
  -DVulkan_GLSLC_EXECUTABLE="%VK%\tools\shaderc\glslc.exe" || exit /b 1
cmake --build build\whisper-vulkan --target whisper-cli || exit /b 1
copy /y build\whisper-vulkan\bin\whisper-cli.exe build\bin\whisper-cli-vulkan.exe >nul || exit /b 1
echo built build\bin\whisper-cli-vulkan.exe (runs on the drivers' own vulkan-1.dll)
popd
