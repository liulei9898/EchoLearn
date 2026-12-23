@echo off
REM Install CosyVoice2 TTS dependencies into the active Python environment (Windows)
REM NOTE: torch must come from the CUDA index, otherwise packages replace it with the CPU build.
if not defined PYTHON set PYTHON=python
set PY=%PYTHON%

%PY% -m pip install torch==2.11.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cu128
%PY% -m pip install transformers==4.51.3 hyperpyyaml omegaconf einops conformer diffusers hydra-core ^
  inflect librosa onnxruntime modelscope wetext scipy tqdm pyarrow matplotlib
REM runtime deps of lightning/rich without touching torch
%PY% -m pip install --no-deps lightning torchmetrics lightning-utilities rich pygments markdown-it-py mdurl ^
  gdown rootutils unidecode x-transformers wget
%PY% -m pip install --no-deps pygments markdown-it-py mdurl
%PY% -c "import torch; print('torch', torch.__version__, torch.cuda.is_available())"
pause