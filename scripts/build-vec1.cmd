@echo off
rem Builds SQLite's vector extension vec1 (third_party\vec1\vec1.c from SQLite 3.54.1's source, vec1 0.8; depbook,
rem D053) into build\bin\vec1.dll, loaded into the archive's SQLite with load_extension. AVX2 (this i7-11800H has it).
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%" || exit /b 1
call "%~dp0vsdev.cmd" || exit /b 1
if not exist third_party\vec1\vec1.c (echo third_party\vec1\vec1.c missing: see depbook, .depbook/ & exit /b 1)
if not exist build\bin mkdir build\bin
if not exist build\vec1 mkdir build\vec1
cl /nologo /O2 /DNDEBUG /arch:AVX2 /Ithird_party\vec1 /Fobuild\vec1\ third_party\vec1\vec1.c /LD /link /OUT:build\bin\vec1.dll || exit /b 1
echo built build\bin\vec1.dll
popd
