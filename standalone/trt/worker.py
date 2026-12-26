"""One isolated yolo-trt process per session. Never send pixels over the pipe."""
import ctypes
import json
import os
from pathlib import Path
import sys
import time


def serve(send):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from pipeline import Pipeline
    from gpu import GeometryChanged, GpuCapture

    user = ctypes.windll.user32
    if not user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4)):
        raise RuntimeError('无法启用物理像素 DPI 模式')
    hwnd, confidence, age = sys.argv[1:]
    model = Pipeline(float(confidence))
    capture = None
    try:
        send(device=model.device_name)
        for request in sys.stdin:
            if request.strip() == 'pause':
                if capture is not None:
                    capture.close()
                    capture = None
                send(paused=True)
                continue
            if request.strip() != 'read':
                raise ValueError('Invalid capture command')
            if capture is None:
                capture = GpuCapture(int(hwnd), model.stream, float(age))
            try:
                # One request can wait briefly for a frame. Never queue another inference.
                deadline = time.perf_counter() + .05
                while True:
                    started = time.perf_counter()
                    boxes = model.read(capture)
                    if boxes is not None:
                        send(boxes=boxes, started=started, interval=capture.interval)
                        break
                    remaining = deadline - time.perf_counter()
                    if remaining <= 0 or not capture.wait_frame(max(1, int(remaining * 1000))):
                        send(drops=capture.drops())
                        break
            except GeometryChanged:
                capture.close()
                capture = None
                send(resized=True)
    finally:
        try:
            if capture is not None:
                capture.close()
        finally:
            model.close()


if __name__ == '__main__':
    # Reserve the original pipe for JSON. TensorRT build logs go to stderr.
    with os.fdopen(os.dup(sys.stdout.fileno()), 'w', encoding='utf-8') as wire:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        sys.stdout = sys.stderr

        def reply(**data):
            print(json.dumps(data, ensure_ascii=False, allow_nan=False), file=wire, flush=True)

        try:
            serve(reply)
        except BrokenPipeError:
            pass
        except Exception as exc:
            reply(error=str(exc) or type(exc).__name__)
            sys.exit(1)
