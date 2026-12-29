@echo off
setlocal DisableDelayedExpansion
set "APP_ROOT=%~dp0"
if exist "%APP_ROOT%.venv\Scripts\pythonw.exe" if exist "%APP_ROOT%run.py" goto source
if exist "%APP_ROOT%dist\HaidouAssistant-*.exe" for /f "delims=" %%F in ('powershell.exe -NoProfile -NonInteractive -Command "Get-ChildItem -LiteralPath (Join-Path $env:APP_ROOT 'dist') -Filter 'HaidouAssistant-*.exe' -File | Sort-Object { ($_.BaseName -replace '^HaidouAssistant-', '') -as [version] } -Descending | Select-Object -First 1 -ExpandProperty Name"') do (
    set "STANDALONE=%%F"
    goto standalone
)
if exist "%APP_ROOT%dist\HaidouAssistant\HaidouAssistant.exe" goto portable
echo Application not found. See README.md for setup instructions.
pause
exit /b 1

:standalone
start "" /D "%APP_ROOT%dist" "%APP_ROOT%dist\%STANDALONE%" %*
exit /b

:portable
start "" /D "%APP_ROOT%dist\HaidouAssistant" "%APP_ROOT%dist\HaidouAssistant\HaidouAssistant.exe" %*
exit /b

:source
start "" /D "%APP_ROOT%" "%APP_ROOT%.venv\Scripts\pythonw.exe" "%APP_ROOT%run.py" %*
exit /b
