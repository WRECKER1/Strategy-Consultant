@echo off
REM ======================================================================
REM  OrgFit Tool - one-time setup for Windows 11
REM  Double-click this file. It will:
REM    1. check Python (3.11 or newer)
REM    2. create a private Python environment in the .venv folder
REM    3. install the required packages (needs internet, about 2-4 minutes)
REM    4. run the configuration check and the automated tests
REM    5. register the "orgfit" connector with the Claude desktop app
REM ======================================================================
setlocal
cd /d "%~dp0"
echo.
echo === OrgFit setup ===============================================
echo Folder: %CD%
echo.

set "PYEXE="
where py >nul 2>nul && py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" >nul 2>nul && set "PYEXE=py -3"
if not defined PYEXE (
  where python >nul 2>nul && python -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" >nul 2>nul && set "PYEXE=python"
)
if not defined PYEXE (
  echo [ERROR] Python 3.11 or newer was not found.
  echo         Install Python 3.12 from https://www.python.org/downloads/
  echo         and TICK "Add python.exe to PATH" on the first installer screen.
  echo         Then double-click setup.bat again.
  goto :fail
)
echo [1/5] Python found:
%PYEXE% --version

if not exist ".venv\Scripts\python.exe" (
  echo [2/5] Creating private environment .venv ...
  %PYEXE% -m venv .venv || goto :fail
) else (
  echo [2/5] Private environment .venv already exists.
)
set "VPY=%CD%\.venv\Scripts\python.exe"

echo [3/5] Installing packages - this needs internet and takes a few minutes ...
"%VPY%" -m pip install --upgrade pip --quiet --disable-pip-version-check
"%VPY%" -m pip install -r requirements.txt --quiet --disable-pip-version-check || goto :fail

echo [4/5] Checking configuration and running tests ...
"%VPY%" -m engine.config_check || goto :fail
"%VPY%" -m pytest -q tests -p no:cacheprovider || goto :fail

echo [5/5] Registering the connector with the Claude desktop app ...
"%VPY%" mcp_server\install_windows.py || goto :fail
"%VPY%" mcp_server\selfcheck.py || goto :fail

echo.
echo === SETUP COMPLETE ==============================================
echo Next: QUIT the Claude desktop app completely (system tray icon,
echo right-click, Quit), open it again, and follow START_HERE.txt, Part C.
echo.
pause
exit /b 0

:fail
echo.
echo === SETUP DID NOT FINISH ========================================
echo Copy the messages above into the feedback form (TESTING_CHECKLIST.txt).
echo.
pause
exit /b 1
