@echo off
REM Start EchoLearn voice server (HTTP + TCP + UDP)
REM Uses "python" from PATH; set PYTHON to a full interpreter path if needed.
cd /d "%~dp0"
if not defined PYTHON set PYTHON=python
"%PYTHON%" -m server.main --protocol http,tcp,udp
pause