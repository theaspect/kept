@echo off
rem Builds build\bin\hello_key.dll (Windows Hello key credential, C++/WinRT from the Windows SDK).
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%" || exit /b 1

set "VSDEV=C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\Tools\VsDevCmd.bat"
if not exist "%VSDEV%" (echo VsDevCmd.bat not found: %VSDEV% & exit /b 1)
call "%VSDEV%" -arch=amd64 -host_arch=amd64 -no_logo || exit /b 1

if not exist build\hello_key mkdir build\hello_key
if not exist build\bin mkdir build\bin
cl /nologo /std:c++20 /EHsc /O2 /W4 /permissive- /MD /LD ^
  native\hello_key\hello_key.cpp ^
  /Fobuild\hello_key\ /Febuild\bin\hello_key.dll ^
  /link WindowsApp.lib || exit /b 1
popd
