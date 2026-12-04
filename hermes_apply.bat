@echo off
title Hermes weak-net apply
echo.
echo   Apply. Prewarm runs first, then official hermes update.
echo   The desktop close and official hermes update run only after prewarm succeeds.
echo   Press any key to run -Apply.
echo.
call :WaitForKey
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0hermes_update.ps1" -Apply -PauseOnExit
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
