@echo off
rem Builds build\bin\win_ocr.dll (Windows' own OCR, C++/WinRT from the Windows SDK).
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%" || exit /b 1

call "%~dp0vsdev.cmd" || exit /b 1

if not exist build\win_ocr mkdir build\win_ocr
if not exist build\bin mkdir build\bin
cl /nologo /std:c++20 /EHsc /O2 /W4 /permissive- /MD /LD ^
  native\win_ocr\win_ocr.cpp ^
  /Fobuild\win_ocr\ /Febuild\bin\win_ocr.dll ^
  /link WindowsApp.lib || exit /b 1
popd
