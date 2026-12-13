@echo off
rem Builds tdjson.dll from the pinned TDLib checkout (third_party\td) with the pinned vcpkg (third_party\vcpkg).
rem Output: build\bin\tdjson.dll plus the OpenSSL and zlib DLLs it needs.
rem Needs Visual Studio 2022 with the C++ workload (MSVC, CMake, Ninja). See .claude\specs\20-technical\10-ARCHITECTURE.md.
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%" || exit /b 1

set "VSDEV=C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\Tools\VsDevCmd.bat"
if not exist "%VSDEV%" (echo VsDevCmd.bat not found: %VSDEV% & exit /b 1)
call "%VSDEV%" -arch=amd64 -host_arch=amd64 -no_logo || exit /b 1

set "VCPKG=%ROOT%\third_party\vcpkg\vcpkg.exe"
if not exist "%VCPKG%" (echo Missing %VCPKG%: see the architecture spec & exit /b 1)
set "VCPKG_DISABLE_METRICS=1"
set "VCPKG_ROOT=%ROOT%\third_party\vcpkg"

echo === vcpkg: gperf, openssl, zlib
"%VCPKG%" install gperf:x64-windows openssl:x64-windows zlib:x64-windows --classic --disable-metrics || exit /b 1

echo === TDLib: our patches (patches\tdlib-*.patch), each applied once
for %%P in ("%ROOT%\patches\tdlib-*.patch") do (
  git -C third_party\td apply --reverse --check "%%~fP" >nul 2>&1 && (echo already applied: %%~nxP) || (
    git -C third_party\td apply "%%~fP" || (echo patch failed: %%~nxP & exit /b 1)
    echo applied: %%~nxP
  )
)

echo === TDLib: configure
cmake -S third_party\td -B build\td -G Ninja ^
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
