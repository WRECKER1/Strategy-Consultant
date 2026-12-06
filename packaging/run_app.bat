@echo off
REM Start the OrgFit analyst app in your browser. Keep this window open while you work; close it to stop the app.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -c "import streamlit" 2>nul || (
  echo The analyst app is not installed on this laptop. See START_HERE.txt, Part B.
  pause
  exit /b 1
)
echo Starting the OrgFit app... your browser opens at http://localhost:8501
".venv\Scripts\python.exe" -m streamlit run app\app.py --browser.gatherUsageStats false
pause
