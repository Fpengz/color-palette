@echo off
title Chromix
echo Starting Chromix. Your browser opens in a moment.
echo Keep this window open while you work. Close it to stop Chromix.
echo.
rem -I ignores any other Python and its settings on this computer.
"%~dp0python\python.exe" -I -X utf8 -m app %*
if not %errorlevel% == 0 (
  echo.
  echo Chromix stopped because of a problem. Send a photo of this window to whoever set it up.
  pause
  exit /b 1
)
