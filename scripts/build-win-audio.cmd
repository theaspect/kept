@echo off
rem Builds build\bin\win_audio.dll (a video's sound as 16 kHz mono WAV through Windows' Media Foundation).
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%" || exit /b 1

set "VSDEV=C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\Tools\VsDevCmd.bat"
if not exist "%VSDEV%" (echo VsDevCmd.bat not found: %VSDEV% & exit /b 1)
call "%VSDEV%" -arch=amd64 -host_arch=amd64 -no_logo || exit /b 1

if not exist build\win_audio mkdir build\win_audio
if not exist build\bin mkdir build\bin
cl /nologo /std:c++20 /EHsc /O2 /W4 /permissive- /MD /LD ^
  native\win_audio\win_audio.cpp ^
  /Fobuild\win_audio\ /Febuild\bin\win_audio.dll ^
  /link mfplat.lib mfreadwrite.lib mfuuid.lib ole32.lib || exit /b 1
popd
