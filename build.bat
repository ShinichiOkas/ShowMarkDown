@echo off
rem ShowMarkDown build script: .venv + PyInstaller -> showmd.exe
rem
rem Usage:
rem   build.bat                          build showmd.exe in this folder
rem   build.bat --install                also copy it to the install dir
rem   build.bat --install --install-dir D:\tools
rem
rem Install dir order (with --install):
rem   --install-dir > env AGENT_INSTALL_DIR > %USERPROFILE%\.local\bin
setlocal
cd /d "%~dp0"

set "VENV_PY=.venv\Scripts\python.exe"

echo [1/3] Checking venv...
if not exist "%VENV_PY%" (
    echo ERROR: %VENV_PY% not found. Create the venv first:
    echo   python -m venv .venv
    echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
    exit /b 1
)

echo [2/3] Checking build dependencies...
"%VENV_PY%" -c "import PyInstaller, webview, markdown, pymdownx, latex2mathml" 2>nul
if errorlevel 1 (
    echo Missing packages. Installing from requirements.txt...
    "%VENV_PY%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo ERROR: pip install failed.
        exit /b 1
    )
)

echo [3/3] Building showmd.exe...
"%VENV_PY%" build.py %*
if errorlevel 1 (
    echo ERROR: build failed.
    exit /b 1
)

echo Done.
endlocal
