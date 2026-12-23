@echo off
REM Start the PyQt5 voice chat client
REM Uses "python" from PATH; set PYTHON to a full interpreter path if needed.
cd /d "%~dp0"
if not defined PYTHON set PYTHON=python
"%PYTHON%" client\client_qt.py
pause