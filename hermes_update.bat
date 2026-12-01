@echo off
title Hermes weak-net prewarm
echo.
echo   Prewarm only. This does not update Hermes and does not close it.
echo   Press any key to run -PrewarmOnly.
echo.
call :WaitForKey
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0hermes_update.ps1" -PrewarmOnly -PauseOnExit
set "RC=%ERRORLEVEL%"
echo.
echo   Log: hermes-weaknet-update.log in the install root.
if "%RC%"=="0" (
    echo Completed. Press any key to exit...
) else (
    echo Stopped. Press any key to exit...
)
call :WaitForKey
exit /b %RC%

:WaitForKey
rem Wait for a key without printing the localized pause message.
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { [void][Console]::ReadKey($true) } catch {}"
exit /b 0
