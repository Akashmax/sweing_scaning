@echo off
rem Removes the scheduled task created by schedule_task.bat.
schtasks /Delete /TN "SwingScanner" /F
echo.
pause
