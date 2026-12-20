@echo off
rem The developer environment every native build script starts from (D175): Visual Studio found by Microsoft's
rem vswhere (2022 on this PC, 2026 on GitHub's windows-2025-vs2026 image), its MSVC 14.44 toolset chosen by name so
rem both compile with the same compiler, and that Visual Studio's own CMake and Ninja first on the PATH.
rem   call "%~dp0vsdev.cmd" || exit /b 1
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" (echo vswhere.exe not found: install Visual Studio 2022 or later with the C++ workload & exit /b 1)
set "VSINSTALL="
for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSINSTALL=%%i"
if not defined VSINSTALL (echo No Visual Studio with the C++ workload found & exit /b 1)
if not exist "%VSINSTALL%\VC\Tools\MSVC\14.44.*" (
  echo The MSVC 14.44 toolset is missing from %VSINSTALL%: add "MSVC v143 - VS 2022 C++ x64/x86 build tools ^(v14.44^)"
  exit /b 1
)
set "PATH=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer;%PATH%"
call "%VSINSTALL%\Common7\Tools\VsDevCmd.bat" -arch=amd64 -host_arch=amd64 -vcvars_ver=14.44 -no_logo || exit /b 1
set "CMAKE_DIR=%VSINSTALL%\Common7\IDE\CommonExtensions\Microsoft\CMake"
set "PATH=%CMAKE_DIR%\CMake\bin;%CMAKE_DIR%\Ninja;%PATH%"
exit /b 0
