@echo off
REM Build llama-cpp-python with CUDA for RTX 5090 (sm_120) + RTX 3060 Ti (sm_86)
setlocal
call "C:\Program Files\Microsoft Visual Studio\2022\Enterprise\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 (echo VCINSTALL FAILED & exit /b 1)
set PATH=%CONDA_PREFIX%;%CONDA_PREFIX%\Scripts;%PATH%
if not defined CUDA_PATH set CUDA_PATH=C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.8
set PATH=%CUDA_PATH%\bin;%PATH%
set PYTHONNOUSERSITE=1
set CMAKE_GENERATOR=Ninja
set "CMAKE_ARGS=-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=86;120 -DGGML_NATIVE=OFF"
set FORCE_CMAKE=1
set DISTUTILS_USE_SDK=1
where cl
where nvcc
if not defined PYTHON set PYTHON=python
"%PYTHON%" -m pip install llama-cpp-python==0.3.37 --no-binary llama-cpp-python --no-build-isolation --no-cache-dir --no-user --force-reinstall --no-deps
endlocal