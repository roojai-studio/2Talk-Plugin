@echo off
REM ===== Change the exe file name here (spaces are allowed) =====
set "APPNAME=2Talk Plugin"
REM ==============================================================
echo === Installing libraries ===
python -m pip install --upgrade pip
python -m pip install pynput pycaw comtypes pyinstaller sounddevice
if errorlevel 1 goto err
echo.
echo === Building exe ===
set FONTARG=
if exist fonts set FONTARG=--add-data "fonts;fonts"
python -m PyInstaller --onefile --noconsole --name "%APPNAME%" --icon icon.ico --add-data "icon.ico;." %FONTARG% --collect-submodules comtypes --collect-submodules pycaw --collect-all sounddevice --collect-all _sounddevice_data Pushtotalk.py
if errorlevel 1 goto err
echo.
echo DONE! Your file is at: dist\%APPNAME%.exe
pause
exit /b 0

:err
echo ERROR: Build failed. Make sure Python is installed and "Add Python to PATH" was checked.
pause
exit /b 1
