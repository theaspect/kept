@echo off
rem Builds the kept app's launchers (D074) from native\launcher\launcher.c: build\launcher\kept.com (console, for a
rem terminal) and build\launcher\kept.exe (no console: a double-click starts serve). The icon, build\launcher\kept.ico,
rem is written first by scripts\build_app.py (the tray icon's drawing).
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%" || exit /b 1

set "VSDEV=C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\Tools\VsDevCmd.bat"
if not exist "%VSDEV%" (echo VsDevCmd.bat not found: %VSDEV% & exit /b 1)
call "%VSDEV%" -arch=amd64 -host_arch=amd64 -no_logo || exit /b 1

if not exist build\launcher mkdir build\launcher
if not exist build\launcher\kept.ico (echo build\launcher\kept.ico missing: run scripts\build_app.py & exit /b 1)
> build\launcher\kept.rc echo 1 ICON "kept.ico"
rc /nologo /fo build\launcher\kept.res build\launcher\kept.rc || exit /b 1

rem kept.com and kept.exe side by side (file names ignore case): a terminal finds .com first (PATHEXT), Explorer
rem starts the .exe; both are ordinary Windows programs (as devenv.com and devenv.exe).
rem /Brepro: no time stamps in the objects and the programs, so the same commit builds the same bytes (D124).
cl /nologo /O2 /W4 /MT /Brepro native\launcher\launcher.c build\launcher\kept.res ^
  /Fobuild\launcher\kept-console.obj ^
  /link /Brepro /SUBSYSTEM:CONSOLE /OUT:build\launcher\kept.com || exit /b 1
cl /nologo /O2 /W4 /MT /Brepro /DKEPT_GUI native\launcher\launcher.c build\launcher\kept.res ^
  /Fobuild\launcher\kept-window.obj ^
  /link /Brepro /SUBSYSTEM:WINDOWS user32.lib /OUT:build\launcher\kept.exe || exit /b 1
popd
