@echo off
rem Makes dist\Vicutera-Setup.exe. Needs Python and Inno Setup 6 (winget install JRSoftware.InnoSetup --scope user).
cd /d "%~dp0"
set PY=build\venv\Scripts\python.exe
if not exist %PY% (py -3 -m venv build\venv || exit /b 1)
%PY% -m pip install --disable-pip-version-check -q -r requirements.txt pywebview==6.2.1 pyinstaller==6.22.3 || exit /b 1
%PY% -m PyInstaller desktop.py --name Vicutera --noconfirm --windowed --log-level WARN --specpath build --workpath build\work --distpath build --icon "%cd%\static\logo.ico" --add-data "%cd%\static;static" --add-data "%cd%\models;models" --hidden-import tkinter.filedialog || exit /b 1
%PY% tests\test_desktop.py || exit /b 1
set ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
if not exist "%ISCC%" set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
"%ISCC%" /Qp installer.iss
