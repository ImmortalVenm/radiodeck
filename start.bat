@echo off
REM Start RadioDeck (script install). Options: --demo  --lan  --server
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Not installed yet. Run install\install_windows.bat first.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" run.py %*
