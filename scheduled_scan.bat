@echo off
rem Run by Windows Task Scheduler (see schedule_task.bat). Writes a log to logs\scan.log.
setlocal
cd /d "%~dp0"
call "%~dp0settings.bat"
set "PYTHONIOENCODING=utf-8"
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe") else (set "PY=python")
if not exist logs mkdir logs

echo ==== %date% %time% scan start ==== >> logs\scan.log
"%PY%" swing_scan.py --backtest --site docs --with-weekly --capital %CAPITAL% --risk %RISK% %EXTRA% >> logs\scan.log 2>&1
if errorlevel 1 (
  echo ==== %date% %time% scan FAILED ==== >> logs\scan.log
  exit /b 1
)

if "%PUBLISH%"=="1" (
  echo ---- publishing docs to GitHub ---- >> logs\scan.log
  git add docs >> logs\scan.log 2>&1
  git commit -m "Swing scan %date%" >> logs\scan.log 2>&1
  git push >> logs\scan.log 2>&1
)
echo ==== %date% %time% scan done ==== >> logs\scan.log
exit /b 0
