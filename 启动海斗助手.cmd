@echo off
setlocal DisableDelayedExpansion
set "APP_ROOT=%~dp0"
if exist "%APP_ROOT%dist\HaidouAssistant\HaidouAssistant.exe" goto portable
if exist "%APP_ROOT%.venv\Scripts\pythonw.exe" goto source
echo Application not found. See README.md for setup instructions.
pause
exit /b 1

:portable
start "" /D "%APP_ROOT%dist\HaidouAssistant" "%APP_ROOT%dist\HaidouAssistant\HaidouAssistant.exe" %*
exit /b

:source
start "" /D "%APP_ROOT%" "%APP_ROOT%.venv\Scripts\pythonw.exe" "%APP_ROOT%run.py" %*
exit /b
