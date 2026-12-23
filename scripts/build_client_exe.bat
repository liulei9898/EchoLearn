@echo off
REM Build the PyQt5 EchoLearn client into a single exe: dist\EchoLearnClient.exe
cd /d "%~dp0.."
for %%I in ("%CD%") do set ROOT=%%~fI
mkdir build\work dist 2>nul
REM Interpreter: "python" from PATH, or pass PYTHON=<full path> when calling this script
if not defined PYTHON set PYTHON=python
set PY=%PYTHON%
REM libexpat.dll lives in <conda env>\Library\bin and must ship next to the exe
set EXPAT_ARG=
if defined CONDA_PREFIX if exist "%CONDA_PREFIX%\Library\bin\libexpat.dll" set EXPAT_ARG=--add-binary "%CONDA_PREFIX%\Library\bin\libexpat.dll;."
"%PY%" -m PyInstaller ^
  --noconfirm --clean --onefile --windowed --name EchoLearnClient ^
  --icon "%ROOT%\assets\app.ico" --add-data "%ROOT%\assets;assets" --paths "%ROOT%" ^
  %EXPAT_ARG% ^
  --collect-all sounddevice --collect-all soundfile ^
  --specpath build --workpath build\work --distpath dist ^
  client\client_qt.py
echo.
echo Build finished: dist\EchoLearnClient.exe
pause