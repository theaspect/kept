@echo off
rem Builds tdjson.dll from the pinned TDLib checkout (third_party\td) with the pinned vcpkg (third_party\vcpkg).
rem Output: build\bin\tdjson.dll plus the OpenSSL and zlib DLLs it needs.
rem Needs Visual Studio 2022 or later with the C++ workload and the MSVC 14.44 toolset (vsdev.cmd) (MSVC, CMake, Ninja). See .claude\specs\20-technical\10-ARCHITECTURE.md.
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%" || exit /b 1

call "%~dp0vsdev.cmd" || exit /b 1

set "VCPKG=%ROOT%\third_party\vcpkg\vcpkg.exe"
if not exist "%VCPKG%" (echo Missing %VCPKG%: see the architecture spec & exit /b 1)
set "VCPKG_DISABLE_METRICS=1"
set "VCPKG_ROOT=%ROOT%\third_party\vcpkg"

echo === vcpkg: gperf, openssl, zlib
rem Installed again each time: classic mode keeps an installed package whatever changed in its port or triplet (kept's
rem edit of OpenSSL's, scripts\vcpkg_ports.py, D223); one built from the same inputs comes back from the binary cache.
"%VCPKG%" remove gperf:x64-windows openssl:x64-windows zlib:x64-windows --recurse --classic --disable-metrics || exit /b 1
"%VCPKG%" install gperf:x64-windows openssl:x64-windows zlib:x64-windows --classic --disable-metrics || exit /b 1

echo === TDLib: our patches (patches\tdlib-*.patch), each applied once
for %%P in ("%ROOT%\patches\tdlib-*.patch") do (
  git -C third_party\td apply --reverse --check "%%~fP" >nul 2>&1 && (echo already applied: %%~nxP) || (
    git -C third_party\td apply "%%~fP" || (echo patch failed: %%~nxP & exit /b 1)
    echo applied: %%~nxP
  )
)

echo === TDLib: configure
rem CCACHE_FOUND=OFF: TDLib uses a ccache it finds; GitHub's image has one, and with MSVC it made no object files
cmake -S third_party\td -B build\td -G Ninja -DCCACHE_FOUND=OFF ^
  -DCMAKE_BUILD_TYPE=Release ^
  -DCMAKE_TOOLCHAIN_FILE="%ROOT%\third_party\vcpkg\scripts\buildsystems\vcpkg.cmake" ^
  -DVCPKG_TARGET_TRIPLET=x64-windows || exit /b 1

echo === TDLib: build tdjson (heavy: about 2-4 GB of RAM per compile job)
cmake --build build\td --target tdjson --parallel 12 || exit /b 1

echo === Collect DLLs into build\bin
if not exist build\bin mkdir build\bin
rem vcpkg's app-local step already placed tdjson.dll's dependencies beside it (zlib 1.4 names its DLL libz.dll).
copy /y build\td\*.dll build\bin\ >nul || exit /b 1
if not exist build\bin\tdjson.dll (echo tdjson.dll missing & exit /b 1)
dir /b build\bin
echo === Done
popd
