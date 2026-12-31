@echo off
setlocal EnableExtensions

title "Nova Tag | Enhanced Apple Music Tagging"

rem Always run from the folder containing this batch file.
pushd "%~dp0"
if errorlevel 1 goto :fatal

set "PYTHON_EXE="
set "UV_EXE="

echo.
echo Nova Tag startup checks
echo -----------------------

rem Find the required Python version and verify that its Tcl/Tk GUI support works.
where py.exe >nul 2>nul
if errorlevel 1 (
    echo Python Launcher was not found. Attempting to install Python 3.13...
    where winget.exe >nul 2>nul
    if errorlevel 1 (
        echo ERROR: Windows Package Manager ^(winget^) is unavailable.
        echo Install Python 3.13 from https://www.python.org/downloads/windows/
        goto :fatal
    )
    winget install --id Python.Python.3.13 --exact --scope user --silent --accept-package-agreements --accept-source-agreements
    if errorlevel 1 (
        echo ERROR: Python 3.13 installation failed.
        goto :fatal
    )
)

for /f "usebackq delims=" %%P in (`py -3.13 -c "import sys; print(sys.executable)" 2^>nul`) do set "PYTHON_EXE=%%P"
if not defined PYTHON_EXE (
    echo Python 3.13 was not found. Attempting to install it...
    where winget.exe >nul 2>nul
    if errorlevel 1 (
        echo ERROR: winget is unavailable. Install Python 3.13 with Tcl/Tk and IDLE from python.org.
        goto :fatal
    )
    winget install --id Python.Python.3.13 --exact --scope user --silent --accept-package-agreements --accept-source-agreements
    if errorlevel 1 (
        echo ERROR: Python 3.13 installation failed.
        goto :fatal
    )
    for /f "usebackq delims=" %%P in (`py -3.13 -c "import sys; print(sys.executable)" 2^>nul`) do set "PYTHON_EXE=%%P"
)
if not defined PYTHON_EXE (
    echo ERROR: Python 3.13 is still unavailable. Close and reopen Windows Terminal, then retry.
    goto :fatal
)

"%PYTHON_EXE%" -c "import tkinter; t=tkinter.Tcl(); assert tkinter.TkVersion >= 8.6" >nul 2>nul
if errorlevel 1 (
    echo ERROR: Python 3.13 is installed but its Tcl/Tk support is missing or damaged.
    echo Repair Python 3.13 from Windows Settings ^> Apps ^> Installed apps.
    echo Choose Modify, enable Tcl/Tk and IDLE, then complete the repair.
    goto :fatal
)
echo [OK] Python 3.13 and Tcl/Tk are available.

rem Locate uv, or install it for the current Windows user with winget.
where uv.exe >nul 2>nul
if not errorlevel 1 set "UV_EXE=uv"
if not defined UV_EXE if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV_EXE if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe" set "UV_EXE=%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe"

if not defined UV_EXE (
    echo uv was not found. Attempting to install it...
    where winget.exe >nul 2>nul
    if errorlevel 1 (
        echo ERROR: uv and winget are unavailable.
        echo Install uv using: winget install --id astral-sh.uv --exact
        goto :fatal
    )
    winget install --id astral-sh.uv --exact --scope user --silent --accept-package-agreements --accept-source-agreements
    if errorlevel 1 (
        echo ERROR: uv installation failed.
        goto :fatal
    )
    if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
    if not defined UV_EXE if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe" set "UV_EXE=%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe"
    if not defined UV_EXE (
        for /f "delims=" %%U in ('where uv.exe 2^>nul') do if not defined UV_EXE set "UV_EXE=%%U"
    )
)
if not defined UV_EXE (
    echo ERROR: uv was installed but could not be located.
    echo Close and reopen Windows Terminal, then retry.
    goto :fatal
)
echo [OK] uv is available.

rem Create or repair the project virtual environment and install locked runtime dependencies.
echo.
echo Checking Nova Tag dependencies. This may take a few minutes on first launch...
"%UV_EXE%" sync --locked --python "%PYTHON_EXE%" --no-dev
if errorlevel 1 (
    echo.
    echo ERROR: Nova Tag could not prepare its Python environment.
    goto :fatal
)

set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo ERROR: The project virtual environment was not created.
    goto :fatal
)

"%PYTHON%" -c "import tkinter, apit.gui; print('Startup requirements verified.')" >nul 2>nul
if errorlevel 1 (
    echo ERROR: The prepared environment failed its final GUI import check.
    echo Run this launcher again. If the error repeats, report it to the Nova Tag project.
    goto :fatal
)

echo [OK] Nova Tag is ready. Starting the application...
echo.
"%PYTHON%" -m apit.gui
if errorlevel 1 (
    echo.
    echo Nova Tag exited with an error. Please copy the message above.
    pause
)

popd
endlocal
exit /b 0

:fatal
echo.
echo Nova Tag could not start because a required component could not be prepared.
pause
popd
endlocal
exit /b 1
