@echo off
rem Builds SQLite's vector extension vec1 (third_party\vec1\vec1.c from SQLite 3.54.1's source, vec1 0.8; ALLOWLIST.md,
rem D053) into build\bin\vec1.dll, loaded into the archive's SQLite with load_extension. AVX2 (this i7-11800H has it).
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%" || exit /b 1
set "VSDEV=C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\Tools\VsDevCmd.bat"
if not exist "%VSDEV%" (echo VsDevCmd.bat not found: %VSDEV% & exit /b 1)
call "%VSDEV%" -arch=amd64 -host_arch=amd64 -no_logo || exit /b 1
if not exist third_party\vec1\vec1.c (echo third_party\vec1\vec1.c missing: see ALLOWLIST.md & exit /b 1)
if not exist build\bin mkdir build\bin
if not exist build\vec1 mkdir build\vec1
cl /nologo /O2 /DNDEBUG /arch:AVX2 /Ithird_party\vec1 /Fobuild\vec1\ third_party\vec1\vec1.c /LD /link /OUT:build\bin\vec1.dll || exit /b 1
echo built build\bin\vec1.dll
popd
