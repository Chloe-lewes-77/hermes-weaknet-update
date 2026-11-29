@echo off
title Hermes weak-net prewarm
echo.
echo   Prewarm only. This does not update Hermes and does not close it.
echo   Press any key to run -PrewarmOnly.
echo.
pause
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0hermes_update.ps1" -PrewarmOnly
echo.
echo   Log: hermes-weaknet-update.log in the install root.
pause
