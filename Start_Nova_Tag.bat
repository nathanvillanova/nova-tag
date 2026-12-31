@echo off
setlocal

title "Nova Tag | Enhanced Apple Music Tagging"

rem Always run from the folder containing this batch file.
pushd "%~dp0"

set "PYTHON=%~dp0.venv\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo ERROR: Nova Tag's project virtual environment was not found.
    echo Expected:
    echo "%PYTHON%"
    echo.
    echo Pull the latest project files and make sure the existing .venv is present.
    pause
    popd
    exit /b 1
)

echo Starting Nova Tag from the project virtual environment...
echo.

"%PYTHON%" -m apit.gui

if errorlevel 1 (
    echo.
    echo Nova Tag exited with an error. Please copy the message above.
    pause
)

popd
endlocal
