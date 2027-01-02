@echo off
setlocal EnableExtensions

title "Nova Tag | Enhanced Apple Music Tagging"

pushd "%~dp0"
if errorlevel 1 goto :fatal

set "PYTHON_EXE="
set "UV_EXE="

echo.
echo Nova Tag startup checks
echo -----------------------

rem Enumerate registered Python installations. The Python Launcher lists
rem versions newest-first; select the newest Python 3.13+ with working Tcl/Tk.
where py.exe >nul 2>nul
if errorlevel 1 goto :install_python

for /f "tokens=1" %%V in ('py -0p 2^>nul') do call :try_python "%%V"
if defined PYTHON_EXE goto :python_ready

:install_python
echo No usable Python 3.13+ installation was found.
echo Attempting to install the latest Python 3 release...
where winget.exe >nul 2>nul
if errorlevel 1 (
    echo ERROR: Windows Package Manager ^(winget^) is unavailable.
    echo Install Python 3.13 or newer from https://www.python.org/downloads/windows/
    goto :fatal
)
winget install --id Python.Python.3.13 --exact --scope user --silent --accept-package-agreements --accept-source-agreements
if errorlevel 1 (
    echo ERROR: Python installation failed.
    goto :fatal
)
rem Refresh PATH/launcher discovery after installation and test again.
for /f "tokens=1" %%V in ('py -0p 2^>nul') do call :try_python "%%V"
if not defined PYTHON_EXE (
    echo ERROR: No Python 3.13+ installation with Tcl/Tk could be found.
    echo Install or repair Python and enable Tcl/Tk and IDLE.
    goto :fatal
)

:python_ready
echo [OK] Python selected: %PYTHON_EXE%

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
    if not defined UV_EXE for /f "delims=" %%U in ('where uv.exe 2^>nul') do if not defined UV_EXE set "UV_EXE=%%U"
)
if not defined UV_EXE (
    echo ERROR: uv was installed but could not be located.
    echo Close and reopen Windows Terminal, then retry.
    goto :fatal
)
echo [OK] uv is available.

set "APP_PYTHON=%~dp0.venv\Scripts\python.exe"

echo.
if exist "%APP_PYTHON%" (
    echo Checking the existing Nova Tag environment...
    "%UV_EXE%" sync --locked --check --python "%PYTHON_EXE%" --no-dev >nul 2>nul
    if not errorlevel 1 (
        echo [OK] Existing environment is up to date. No installation needed.
        goto :environment_ready
    )
    echo The environment is missing or out of date. Repairing it...
) else (
    echo First launch: preparing the Nova Tag environment...
)

"%UV_EXE%" sync --locked --python "%PYTHON_EXE%" --no-dev
if errorlevel 1 (
    echo.
    echo ERROR: Nova Tag could not prepare its Python environment.
    goto :fatal
)

if not exist "%APP_PYTHON%" (
    echo ERROR: The project virtual environment was not created.
    goto :fatal
)

:environment_ready

"%APP_PYTHON%" -c "import tkinter, novatag.gui; print('Startup requirements verified.')" >nul 2>nul
if errorlevel 1 (
    echo ERROR: The prepared environment failed its final GUI import check.
    goto :fatal
)

echo [OK] Nova Tag is ready. Starting the application...
echo.
"%APP_PYTHON%" -m novatag.gui
if errorlevel 1 (
    echo.
    echo Nova Tag exited with an error. Please copy the message above.
    pause
)

popd
endlocal
exit /b 0

:try_python
if defined PYTHON_EXE exit /b 0
set "PY_TAG=%~1"
if /i not "%PY_TAG:~0,3%"=="-V:" exit /b 0
set "PY_VERSION=%PY_TAG:~3%"
for /f "delims=" %%P in ('py -%PY_VERSION% -c "import sys; print(sys.executable)" 2^>nul') do set "PY_CANDIDATE=%%P"
if not defined PY_CANDIDATE exit /b 0
"%PY_CANDIDATE%" -c "import sys, tkinter; t=tkinter.Tcl(); assert sys.version_info >= (3,13) and tkinter.TkVersion >= 8.6" >nul 2>nul
if errorlevel 1 (
    set "PY_CANDIDATE="
    exit /b 0
)
set "PYTHON_EXE=%PY_CANDIDATE%"
exit /b 0

:fatal
echo.
echo Nova Tag could not start because a required component could not be prepared.
pause
popd
endlocal
exit /b 1
