@echo off
setlocal
set "ROOT=%~dp0"
if not exist "%ROOT%.venv\Scripts\python.exe" (
    >&2 echo Set up the project virtual environment first. See README.md.
    exit /b 1
)
"%ROOT%.venv\Scripts\python.exe" -I "%ROOT%remote_prompt.py" %*
exit /b %errorlevel%
