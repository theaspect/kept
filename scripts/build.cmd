@echo off
rem Builds everything kept needs, from nothing, with no manual step; parts already built are skipped (BUILD.md):
rem   scripts\build.cmd                  fetch missing sources (checked against their pins), build what is not built,
rem                                      then the app, tested on its own Python
rem   scripts\build.cmd --install        ... and install it (stop kept from its tray icon first)
rem   scripts\build.cmd --force llama    build a part again;  --list: the parts and their state;  --no-app
python "%~dp0build.py" %*
