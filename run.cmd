@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Python environment not found. Run setup.cmd first in this folder.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "dot_assistant.py"
