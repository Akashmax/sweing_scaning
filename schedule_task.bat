@echo off
rem Registers the Windows task (default: every Mon-Fri at 19:00).
rem Sirf hafte me ek baar chahiye to:  schedule_task.bat -Days Friday
rem Time badalna ho to:               schedule_task.bat -Time 18:30
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0schedule_task.ps1" %*
echo.
pause
