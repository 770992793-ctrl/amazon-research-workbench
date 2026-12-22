@echo off
setlocal
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0" || goto badpath
where py >nul 2>nul
if errorlevel 1 goto checkpython
py -3 -c "import sys;sys.exit(sys.version_info < (3,9))" >nul 2>nul
if not errorlevel 1 goto usepy
:checkpython
where python >nul 2>nul
if errorlevel 1 goto badver
python -c "import sys;sys.exit(sys.version_info < (3,9))" >nul 2>nul
if errorlevel 1 goto badver
python app.py
goto done
:usepy
py -3 app.py
goto done
:badpath
echo Extract the ZIP into a local writable folder and try again.
pause
exit /b 1
:badver
echo Python 3.9+ not found. Install Python and retry.
pause
exit /b 1
:done
set "RC=%errorlevel%"
if "%RC%"=="0" exit /b 0
echo Exit code: %RC%. Run doctor.py to check the installation.
pause
exit /b %RC%
