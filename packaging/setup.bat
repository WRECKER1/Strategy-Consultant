@echo off
REM ======================================================================
REM  OrgFit Tool - one-time setup for Windows 11
REM  Double-click this file. It will:
REM    1. check Python (3.12 to 3.15)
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
REM Find the best installed Python: x64 first (it has ready-made packages for everything, also on ARM laptops
REM through Windows' built-in emulation), versions 3.13, 3.12, 3.14, 3.15. See packaging\find_python.py.
set "BOOT="
where py >nul 2>nul && set "BOOT=py -3"
if not defined BOOT ( where python >nul 2>nul && set "BOOT=python" )
if defined BOOT (
  for /f "usebackq delims=" %%P in (`%BOOT% packaging\find_python.py -v`) do set "PYEXE=%%P"
)
if not defined PYEXE (
  echo [ERROR] Python 3.12, 3.13, 3.14 or 3.15 was not found.
  echo         Install Python 3.13 from https://www.python.org/downloads/windows/
  echo         Choose "Windows installer (64-bit)" - also on ARM/Snapdragon laptops.
  echo         TICK "Add python.exe to PATH" on the first installer screen.
  echo         Then double-click setup.bat again.
  goto :fail
)
echo [1/5] Python found: %PYEXE%
"%PYEXE%" -c "import sys,sysconfig; print('       Python', sys.version.split()[0], sysconfig.get_platform())"
"%PYEXE%" packaging\venv_check.py

if not exist ".venv\Scripts\python.exe" (
  echo [2/5] Creating private environment .venv ...
  "%PYEXE%" -m venv .venv || goto :fail
) else (
  echo [2/5] Private environment .venv already exists.
)
set "VPY=%CD%\.venv\Scripts\python.exe"

echo [3/5] Installing packages - this needs internet and takes a few minutes ...
"%VPY%" -m pip install --upgrade pip --quiet --disable-pip-version-check
REM --only-binary: install ready-made packages only. Never compile on the laptop (compilers are often
REM blocked by Windows Smart App Control or institute security policies).
"%VPY%" -m pip install -r requirements.txt --only-binary=:all: --quiet --disable-pip-version-check
if errorlevel 1 (
  echo.
  echo [ERROR] Package installation failed. Common causes:
  echo   - no internet, or a proxy/firewall blocking pypi.org
  echo   - an old .venv folder from an earlier attempt: delete the .venv folder
  echo     inside this folder and double-click setup.bat again
  goto :fail
)
"%VPY%" packaging\import_check.py || goto :fail

echo       Installing the analyst app (optional) ...
"%VPY%" -m pip install streamlit==1.68.0 --only-binary=:all: --quiet --disable-pip-version-check
if errorlevel 1 (
  echo       [NOTE] The analyst app could not be installed with this Python.
  echo       On an ARM/Snapdragon laptop: install Python 3.13 "Windows installer (64-bit)" from
  echo       python.org as well, then run setup.bat again - it picks the 64-bit Python by itself.
  echo       Everything else already works.
)
echo [4/5] Checking configuration and running tests ...
"%VPY%" -m engine.config_check || goto :fail
"%VPY%" -m pytest -q tests -p no:cacheprovider || goto :fail

echo [5/5] Registering the connector with the Claude desktop app ...
echo       Make sure Claude is fully QUIT (system tray icon, right-click, Quit), then
pause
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
