@echo off
setlocal
if not exist "%~dp0.venv\Scripts\python.exe" (
    >&2 echo Set up the project virtual environment first. See README.md.
    exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -I "%~dp0remote_prompt.py" %*
exit /b %errorlevel%
