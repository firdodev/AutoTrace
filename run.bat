@echo off
rem Starts AutoTrace from source using the project's virtual environment.
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Setting up the virtual environment ^(first run only^)...
    py -3 -m venv .venv || goto :fail
    ".venv\Scripts\python.exe" -m pip install --upgrade pip || goto :fail
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail
)
start "" ".venv\Scripts\pythonw.exe" main.py %*
exit /b 0
:fail
echo Setup failed. Make sure Python 3.11+ is installed ^(py -3 --version^).
pause
exit /b 1
