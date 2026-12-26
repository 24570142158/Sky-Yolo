"""Synchronous, one-frame-at-a-time bridge from yolo-sky to yolo-trt."""
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent / 'trt'


def interpreter():
    override = os.getenv('SKY_YOLO_TRT_PYTHON') or os.getenv('CUDA_PY')
    if override:
        path = Path(override).expanduser()
        if not path.is_file():
            raise RuntimeError(f'TensorRT 解释器不存在，请检查 SKY_YOLO_TRT_PYTHON 或 CUDA_PY：{path}')
        return path.resolve()
    candidates = [Path(sys.prefix).parent / 'yolo-trt']
    registry = Path.home() / '.conda' / 'environments.txt'
    if registry.is_file():
        candidates.extend(Path(line.strip()) for line in registry.read_text(encoding='utf-8-sig').splitlines())
    for env in candidates:
        if env.name.lower() == 'yolo-trt' and (env / 'python.exe').is_file():
            return env / 'python.exe'
    raise RuntimeError('找不到 yolo-trt 环境，请按 README 安装或设置 SKY_YOLO_TRT_PYTHON')


def ensure_capture():
    if (ROOT / 'capture.dll').is_file():
        return
    # The desktop service reserves stdin/stdout for its JSON protocol.
    result = subprocess.run(
        [os.environ.get('ComSpec', 'cmd.exe'), '/d', '/c', 'build.cmd'], cwd=ROOT,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode or not (ROOT / 'capture.dll').is_file():
        detail = result.stdout.decode('mbcs', errors='replace').strip()[-600:]
        raise RuntimeError(f'无法构建 capture.dll。请安装 MSVC x64 和 Windows SDK 后运行 {ROOT / "build.cmd"}，'
                           f'或从完整包复制 capture.dll 到 {ROOT}。{detail}')


class TrtClient:
    def __init__(self, hwnd, conf, max_age_ms):
        python = interpreter()
        ensure_capture()
        self.process = subprocess.Popen(
            [str(python), '-I', '-B', '-X', 'utf8', '-u', str(ROOT / 'worker.py'),
             str(hwnd), str(conf), str(max_age_ms)],
            cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
            encoding='utf-8', creationflags=subprocess.CREATE_NO_WINDOW)

    def receive(self, command=None):
        if command:
            self.process.stdin.write(command + '\n')
            self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError('TensorRT 进程意外退出，请检查 yolo-trt、显卡驱动和可用显存')
        data = json.loads(line)
        if 'error' in data:
            raise RuntimeError('TensorRT · ' + data['error'])
        return data

    def close(self):
        try:
            self.process.stdin.close()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        finally:
            self.process.stdout.close()
