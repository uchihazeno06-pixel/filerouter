@echo off
setlocal

echo Checking for running background watchers (pythonw.exe)...
tasklist /FI "IMAGENAME eq pythonw.exe" | find /I "pythonw.exe" >nul
if errorlevel 1 (
    echo No pythonw.exe background watchers are currently running.
    goto :done
)

echo Stopping all pythonw.exe processes...
taskkill /F /IM pythonw.exe /T >nul 2>&1

tasklist /FI "IMAGENAME eq pythonw.exe" | find /I "pythonw.exe" >nul
if errorlevel 1 (
    echo All pythonw.exe background watchers have been stopped.
) else (
    echo Some pythonw.exe processes may still be active.
)

:done
timeout /t 2 >nul
endlocal