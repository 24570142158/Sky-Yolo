@echo off
setlocal
cd /d "%~dp0"
if defined SKY_YOLO_TRT_PYTHON set "CUDA_PY=%SKY_YOLO_TRT_PYTHON%"
if not defined CUDA_PY if /i "%CONDA_DEFAULT_ENV%"=="yolo-trt" set "CUDA_PY=%CONDA_PREFIX%\python.exe"
if not defined CUDA_PY (
    echo Activate the yolo-trt environment or set SKY_YOLO_TRT_PYTHON to its python.exe.
    exit /b 1
)
if not exist build mkdir build
set "TEMP=%CD%\build"
set "TMP=%TEMP%"
"%CUDA_PY%" -I -B -c "import sys,pathlib; sys.exit(0 if sys.version_info[:2] == (3,11) and pathlib.Path(sys.prefix).name.lower() == 'yolo-trt' else 'Expected the yolo-trt Python 3.11 environment')" || exit /b 1
"%CUDA_PY%" -I -B -m pip --isolated install --disable-pip-version-check --no-cache-dir --only-binary=:all: --timeout 90 --extra-index-url https://download.pytorch.org/whl/cu128 -r requirements-trt.txt || exit /b 1
"%CUDA_PY%" -I -B -m pip --isolated install --disable-pip-version-check --no-cache-dir --only-binary=:all: --index-url https://pypi.nvidia.com --extra-index-url https://pypi.org/simple --timeout 90 --retries 3 tensorrt-cu12-bindings==10.13.3.9.post1 tensorrt-cu12-libs==10.13.3.9.post1 || exit /b 1
"%CUDA_PY%" -I -B -m pip check
exit /b %errorlevel%
