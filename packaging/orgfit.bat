@echo off
REM Command-line helper. Examples (in a Command Prompt opened in this folder):
REM   orgfit status --run runs\T1_coherent_misfit\20261203-101500
REM   orgfit accept-verified --run runs\T1_coherent_misfit\<run> --analyst "Your Name"
REM   orgfit resume --run runs\T1_coherent_misfit\<run> --analyst "Your Name"
REM   orgfit run --case cases\T1_coherent_misfit --mode replay
REM   orgfit selfcheck
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  exit /b 1
)
if /I "%~1"=="selfcheck" (
  ".venv\Scripts\python.exe" mcp_server\selfcheck.py
  exit /b %ERRORLEVEL%
)
".venv\Scripts\python.exe" -m engine.orchestrator %*
