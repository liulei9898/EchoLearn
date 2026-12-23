@echo off
REM Build the voice-chat server into dist_server\EchoLearnServer (one-folder mode)
REM Models stay outside the exe: put the "models" folder next to EchoLearnServer.exe
setlocal
cd /d "%~dp0.."
for %%I in ("%CD%") do set ROOT=%%~fI
REM Interpreter: "python" from PATH, or pass PYTHON=<full path> when calling this script
if not defined PYTHON set PYTHON=python
set PY=%PYTHON%
REM Locate piper's espeak-ng data inside the current environment
"%PY%" -c "import pathlib,piper_tts;print(pathlib.Path(piper_tts.__file__).parent,end='')" > "%TEMP%\echolearn_piper.txt" 2>nul
set PIPER_PKG=
if exist "%TEMP%\echolearn_piper.txt" set /p PIPER_PKG=<"%TEMP%\echolearn_piper.txt"
if not defined PIPER_PKG (
  echo ERROR: piper-tts is not installed in %PY%
  exit /b 1
)

"%PY%" -m PyInstaller --noconfirm --clean --onedir --console --name EchoLearnServer ^
  --icon "%ROOT%\assets\app.ico" ^
  --paths "%ROOT%" ^
  --paths "%ROOT%\third_party\CosyVoice-main" ^
  --paths "%ROOT%\third_party\CosyVoice-main\third_party\Matcha-TTS" ^
  --collect-submodules cosyvoice --collect-submodules matcha ^
  --collect-all llama_cpp --collect-all ctranslate2 --collect-all onnxruntime ^
  --collect-all faster_whisper --collect-all wetext --collect-all piper --collect-all sv_ttk ^
  --collect-all pystray --collect-all PIL ^
  --collect-all conformer --collect-all einops --collect-all omegaconf ^
  --collect-all jsonref --collect-all hyperpyyaml --collect-all inflect ^
  --collect-all huggingface_hub ^
  --collect-all hydra --collect-all lightning --collect-all lightning_utilities ^
  --collect-all torchmetrics --collect-all pytz --collect-all gdown --collect-all wget ^
  --collect-all rich ^
  --add-data "%PIPER_PKG%\espeak-ng-data;piper_tts\espeak-ng-data" ^
  --add-data "%ROOT%\third_party\CosyVoice-main\cosyvoice;cosyvoice" ^
  --add-data "%ROOT%\third_party\CosyVoice-main\third_party\Matcha-TTS\matcha;matcha" ^
  --exclude-module gradio --exclude-module deepspeed --exclude-module vllm ^
  --exclude-module tensorflow --exclude-module IPython ^
  --specpath build_server --workpath build_server\work --distpath dist_server ^
  server_launcher.py
if errorlevel 1 goto :fail

REM 配置文件与素材（图标、参考音色）随包放置
copy /y config.yaml dist_server\EchoLearnServer\ >nul
copy /y config.8gb.yaml dist_server\EchoLearnServer\ >nul
copy /y config.8gb-lite.yaml dist_server\EchoLearnServer\ >nul
robocopy assets dist_server\EchoLearnServer\assets /E /NFL /NDL /NJH /NJS >nul

echo.
echo Build OK: dist_server\EchoLearnServer\EchoLearnServer.exe
echo Copy the "models" folder (about 9.2GB) next to EchoLearnServer.exe
echo For local testing you can use a junction: mklink /J dist_server\EchoLearnServer\models models
pause
exit /b 0

:fail
echo Build FAILED, see build_server\pyinstaller.log
pause
exit /b 1