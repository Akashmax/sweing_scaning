@echo off
rem One-time setup: creates a private Python environment (.venv), installs the
rem libraries and runs the tests. Double-click to run.
setlocal
cd /d "%~dp0"
echo.
echo === Swing Scanner setup ===
echo.

set "PYEXE="
where py >nul 2>nul && set "PYEXE=py -3"
if not defined PYEXE (
  where python >nul 2>nul && set "PYEXE=python"
)
if not defined PYEXE goto :nopython
%PYEXE% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto :nopython

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] Python environment bana rahe hain...
  %PYEXE% -m venv .venv
  if errorlevel 1 goto :fail
)
echo [2/3] Libraries install ho rahi hain - pandas, numpy, yfinance, requests...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fail

echo [3/3] Tests chal rahe hain...
".venv\Scripts\python.exe" -m unittest discover -s tests
if errorlevel 1 goto :fail

echo.
echo Setup ho gaya. Ab "run_scan.bat" par double-click karein.
echo Roz (Mon-Fri) shaam 7 baje automatic chalane ke liye "schedule_task.bat" chalayein.
echo.
pause
exit /b 0

:nopython
echo Python 3.10 ya naya nahi mila.
echo https://www.python.org/downloads/ se install karein.
echo Install karte waqt "Add python.exe to PATH" zaroor tick karein, phir ye file dobara chalayein.
echo.
pause
exit /b 1

:fail
echo.
echo Setup me error aaya - upar ka message dekhein. Internet connection check karke dobara chalayein.
echo.
pause
exit /b 1
