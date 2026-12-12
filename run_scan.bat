@echo off
rem Manual run: scans, updates the website folder (docs\) and opens the report.
rem Double-click to run (best after 3:45 PM IST on a trading day).
setlocal
cd /d "%~dp0"
call "%~dp0settings.bat"
set "PYTHONIOENCODING=utf-8"
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe") else (set "PY=python")

"%PY%" swing_scan.py --backtest --site docs --with-weekly --capital %CAPITAL% --risk %RISK% %EXTRA% --open %*
if errorlevel 1 (
  echo.
  echo Scan fail hua - upar ka message dekhein (aksar internet / data source ki dikkat hoti hai^).
)
echo.
pause
