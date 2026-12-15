@echo off
rem Builds everything Kept needs, then the Windows app (BUILD.md):
rem   scripts\build-all.cmd             native parts, then dist\Kept and its zip, tested on the bundled Python
rem   scripts\build-all.cmd --install   ... and installs it to %LOCALAPPDATA%\Programs\Kept (stop Kept first)
rem Required parts stop the build when they fail; an optional part whose sources are not checked out is skipped with
rem a note (the app then lacks it, and says so on its settings page).
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%" || exit /b 1

echo == TDLib (required)
call scripts\build-tdlib.cmd || (echo TDLib did not build & exit /b 1)
echo == Windows Hello (required)
call scripts\build-hello-key.cmd || (echo hello_key did not build & exit /b 1)
echo == Windows OCR and picture conversion
call scripts\build-win-ocr.cmd || (echo win_ocr did not build & exit /b 1)
echo == Windows audio and video frames
call scripts\build-win-audio.cmd || (echo win_audio did not build & exit /b 1)

if exist third_party\vec1\vec1.c (
  echo == vec1, search by meaning
  call scripts\build-vec1.cmd || (echo vec1 did not build & exit /b 1)
) else (echo -- skipped vec1: third_party\vec1 is not there, see BUILD.md)

if exist third_party\whisper.cpp\CMakeLists.txt (
  echo == Whisper, CPU and Vulkan
  call scripts\build-whisper.cmd || (echo whisper-cli did not build & exit /b 1)
  call scripts\build-whisper.cmd vulkan || (echo whisper-cli-vulkan did not build & exit /b 1)
) else (echo -- skipped Whisper: third_party\whisper.cpp is not there, see BUILD.md)

if exist third_party\llama.cpp\CMakeLists.txt (
  echo == llama.cpp, embeddings and vision models
  call scripts\build-llama.cmd || (echo llama.cpp did not build & exit /b 1)
) else (echo -- skipped llama.cpp: third_party\llama.cpp is not there, see BUILD.md)

echo == the app (launchers, Python, program; the tests run on the bundled Python)
python scripts\build_app.py --check %* || (echo the app did not build & exit /b 1)
popd
