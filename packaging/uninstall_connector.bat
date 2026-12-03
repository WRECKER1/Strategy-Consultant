@echo off
REM Removes the "orgfit" connector from the Claude desktop app's settings.
REM Your other connectors are kept. Delete this folder afterwards to remove the tool.
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" mcp_server\install_windows.py --remove
) else (
  python mcp_server\install_windows.py --remove
)
echo Quit and reopen the Claude desktop app to finish.
pause
