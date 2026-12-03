@echo off
setlocal EnableExtensions
title Engineering Knowledge Extractor

rem ---- Locate the project folder (zip root, or scripts\ inside the repo) ----
set "ROOT=%~dp0"
if not exist "%ROOT%run_gui.py" set "ROOT=%~dp0..\"
if not exist "%ROOT%run_gui.py" (
    echo ERROR: run_gui.py was not found. Please unzip the whole folder first,
    echo then start this file again from inside the unzipped folder.
    pause
    exit /b 1
)
cd /d "%ROOT%"

if not exist "papers\input" mkdir "papers\input"

rem ---- 1. Private Python environment (.venv) ----
if not exist ".venv\Scripts\python.exe" goto makevenv

".venv\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 (
    echo The existing .venv does not work on this computer ^(copied from another PC
    echo or built with an older Python^). Rebuilding it automatically...
    rmdir /s /q ".venv"
    goto makevenv
)

".venv\Scripts\python.exe" -c "import webview, fitz, google.genai, pdfplumber, pydantic, dotenv" >nul 2>nul
if errorlevel 1 goto install
goto env

:makevenv
set "PY="
call :trypy py -3
if not defined PY call :trypy python
if not defined PY goto nopython
echo.
echo Creating the private Python environment ^(first run only, about 1-2 minutes^)...
%PY% -m venv ".venv"
if errorlevel 1 (
    echo.
    echo ERROR: Could not create the Python environment. Please send a screenshot
    echo of this window to the person who gave you this tool.
    pause
    exit /b 1
)

:install
echo.
echo Installing the required components ^(needs internet, about 2-5 minutes^)...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto installfail
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements-gui.txt
if errorlevel 1 goto installfail
".venv\Scripts\python.exe" -c "import webview, fitz, google.genai, pdfplumber, pydantic, dotenv" >nul 2>nul
if errorlevel 1 goto installfail
goto env

rem ---- 2. Personal API key (.env) ----
:env
if not exist ".env" if exist ".env.example" copy /y ".env.example" ".env" >nul
findstr /r /b /c:"GEMINI_API_KEY[_0-9]*=[^ ]" ".env" >nul 2>nul
if not errorlevel 1 goto run
echo.
echo ============================================================
echo  One-time step: add your own free Gemini API key
echo ============================================================
echo  1. Get a free key at https://aistudio.google.com/app/apikey
echo  2. Notepad opens now. Paste the key right after GEMINI_API_KEY_1=
echo     ^(no spaces, no quotes^)
echo  3. Save the file ^(Ctrl+S^) and close Notepad.
echo.
pause
notepad ".env"
findstr /r /b /c:"GEMINI_API_KEY[_0-9]*=[^ ]" ".env" >nul 2>nul
if errorlevel 1 (
    echo.
    echo No API key found in .env. Start this file again after adding one.
    pause
    exit /b 1
)

rem ---- 3. Start the tool ----
:run
echo.
echo Starting Engineering Knowledge Extractor. Keep this window open while you work.
".venv\Scripts\python.exe" run_gui.py
if errorlevel 1 (
    echo.
    echo The tool closed with an error ^(see above^).
    pause
)
exit /b 0

:nopython
echo.
echo ============================================================
echo  Python 3.11 or newer was not found on this computer
echo ============================================================
echo  1. Download Python from https://www.python.org/downloads/windows/
echo  2. Run the installer, tick "Add python.exe to PATH" and choose
echo     "Install Now" ^(no administrator rights needed^).
echo  3. Start this file again.
echo.
pause
exit /b 1

:installfail
echo.
echo ERROR: Installing the components failed. Check your internet connection
echo ^(a company proxy or VPN can block it^) and start this file again.
pause
exit /b 1

:trypy
%* -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3, 11) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=%*"
exit /b 0
