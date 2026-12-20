@echo off
rem Builds build\bin\hello_key.dll (Windows Hello key credential, C++/WinRT from the Windows SDK).
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%" || exit /b 1

call "%~dp0vsdev.cmd" || exit /b 1

if not exist build\hello_key mkdir build\hello_key
if not exist build\bin mkdir build\bin
cl /nologo /std:c++20 /EHsc /O2 /W4 /permissive- /MD /LD ^
  native\hello_key\hello_key.cpp ^
  /Fobuild\hello_key\ /Febuild\bin\hello_key.dll ^
  /link WindowsApp.lib || exit /b 1
popd
