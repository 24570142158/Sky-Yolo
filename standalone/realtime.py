"""Standalone WGC detection with DirectML or low-latency TensorRT FP16."""
import argparse
import ctypes
import sys
import threading
import time
from collections import deque
from pathlib import Path

import cv2
import numpy as np
import pywintypes
import win32gui as gui

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    if __package__:
        from .wgc_fast import WindowCapture
    else:
        from wgc_fast import WindowCapture
except (ImportError, OSError, AttributeError):
    # CLI discovery and TensorRT do not require either WGC Python binding.
    WindowCapture = None

if __package__ and '.' in __package__:
    from ..yolo_runtime import add_model_option, load_yolo, next_deadline
    from ..targets import candle_overlay
else:
    from yolo_runtime import add_model_option, load_yolo, next_deadline
    from targets import candle_overlay

SOURCE = (1920, 1080)
SMALL = (1280, 720)
# Only the standalone detector uses this limit. Shared workers keep YOLO_FPS.
MAX_FPS = 120
DEFAULT_CONF = 0.25
BACKENDS = ('directml', 'tensorrt')
DEFAULT_AGE_MS = 6.


def windows():
    items = []

    def visit(hwnd, _):
        title = gui.GetWindowText(hwnd)
        if title and gui.IsWindowVisible(hwnd) and gui.GetClassName(hwnd) != 'Progman':
            items.append((hwnd, title, gui.GetClassName(hwnd)))

    gui.EnumWindows(visit, None)
    return items


def state(hwnd):
    if not gui.IsWindow(hwnd):
        return '窗口已关闭', None
    if gui.IsIconic(hwnd) or not gui.IsWindowVisible(hwnd):
        return '窗口不可见，已暂停', None
    _, _, w, h = gui.GetClientRect(hwnd)
    if (w, h) != SOURCE:
        return f'客户区为 {w}×{h}，需要 1920×1080；未采集', None
    return '正在检测', gui.ClientToScreen(hwnd, (0, 0))


def downsample(frame):
    if frame.shape != (SOURCE[1], SOURCE[0], 4):
        raise ValueError(f'WGC 实际帧为 {frame.shape[1]}×{frame.shape[0]}，已丢弃')
    return cv2.cvtColor(cv2.resize(frame, SMALL, interpolation=cv2.INTER_AREA), cv2.COLOR_BGRA2RGB)


def read_latest(cap):
    mapped = cap.get_frame()
    if mapped is None:
        return None
    try:
        ptr, w, h, pitch = mapped
        buf = (ctypes.c_ubyte * (h * pitch)).from_address(ptr)
        frame = np.ndarray((h, w, 4), np.uint8, buffer=buf, strides=(pitch, 4, 1))
        return downsample(frame)  # owned 720p image; release the full-size mapping before inference
    finally:
        cap.release_frame()


class Live:
    def __init__(self, target, args, report=None):
        self.hwnd, self.title, self.cls = target
        self.args = args
        self.backend = getattr(args, 'backend', 'directml')
        self.trt = None
        self.frame_ready = threading.Event()
        self.report = report or (lambda message: print(message, flush=True))
        # Single-writer snapshots: a new token invalidates pending results after capture eligibility changes.
        self.token = None
        self.latest = (None, 0, [], 0.)
        self.totals = (0, 0.)  # Completed frames and total read-to-result seconds.
        self.error = None
        self.capture_type = WindowCapture
        self.stop = threading.Event()

    def worker(self):
        try:
            if self.backend == 'tensorrt':
                if __package__:
                    from .trt_client import TrtClient
                else:
                    from trt_client import TrtClient
                age = self.args.max_age_ms
                self.report('正在加载 TensorRT FP16，首次构建引擎可能需要数分钟')
                self.trt = TrtClient(self.hwnd, self.args.conf, age)
                try:
                    device = self.trt.receive()['device']
                    self.report(f'TensorRT FP16 | {device} | 最新帧 ≤ {age:g} ms | 目标 {self.args.fps} FPS')
                    self.detect(None)
                finally:
                    self.trt.close()
            else:
                if self.capture_type is None:
                    try:
                        from wgc_python import WindowCapture as StandardCapture
                    except (ImportError, OSError, AttributeError) as exc:
                        raise RuntimeError('请恢复 standalone/wgc_fast/wgc_python.dll，'
                                           '或运行 python -m pip install wgc-python==2.1.2') from exc
                    self.capture_type = StandardCapture
                    self.report('专用 WGC 采集库不可用，使用 wgc-python 系统默认采集间隔')
                model = load_yolo(self.args.yolo_model)
                self.report(f'{model.device_name} | 目标 {self.args.fps} FPS')
                self.detect(model)
        except Exception as exc:
            self.error = exc

    def detect(self, model):
        cap = None
        completed = deque(maxlen=self.args.fps + 1)
        last_token = None
        next_capture = 0.
        try:
            while not self.stop.is_set():
                delay = next_capture - time.perf_counter()
                if delay > 0:
                    if delay <= .05:
                        time.sleep(delay)
                    else:
                        self.stop.wait(delay)
                    continue
                token = self.token
                if token is None or state(self.hwnd)[1] is None:
                    if last_token is not None:
                        if self.trt:
                            self.trt.receive('pause')
                        elif cap is not None:
                            cap.close()
                            cap = None
                        last_token = None
                    self.latest = (None, 0, [], 0.)
                    self.stop.wait(.05)
                    continue
                if token is not last_token:
                    if gui.FindWindow(self.cls, self.title) != self.hwnd:
                        raise RuntimeError('目标标题变化或不唯一，请重新选择窗口')
                    if self.trt and last_token is not None:
                        self.trt.receive('pause')
                    if not self.trt and cap is None:
                        cap = self.capture_type(self.title, self.cls, client_area_only=True, capture_cursor=False)
                        cap.resume()
                        self.report_interval(getattr(cap, 'update_interval_ms', None))
                    last_token = token
                    last_frame = -1
                    last_good = time.perf_counter()
                    last_warning = ''
                    completed.clear()

                raw = None
                if self.trt:
                    data = self.trt.receive('read')
                    raw = data.get('boxes')
                    if raw is not None:
                        started = data['started']  # perf_counter uses the same clock across processes
                        if not completed:
                            self.report_interval(data['interval'])
                    elif data.get('resized'):
                        self.latest = (None, 0, [], 0.)
                        self.stop.wait(.05)
                else:
                    started = time.perf_counter()
                    number = cap.get_frame_count()
                    if number != last_frame:
                        try:
                            small = read_latest(cap)
                        except ValueError as exc:
                            self.latest = (None, 0, [], 0.)
                            if str(exc) != last_warning:
                                self.report(str(exc))
                            last_warning = str(exc)
                            last_frame = number
                            small = None
                        if small is not None and token is self.token:
                            raw = model.predict_rgb(small, conf=self.args.conf)
                            last_frame = number

                if raw is not None:
                    next_capture = next_deadline(next_capture, started, self.args.fps)
                    boxes = candle_overlay(raw)
                    last_good, last_warning = time.perf_counter(), ''
                    completed.append(last_good)
                    fps = (len(completed) - 1) / (last_good - completed[0]) if len(completed) > 1 else 0.
                    if token is self.token and not self.stop.is_set():
                        count, work = self.totals
                        self.totals = (count + 1, work + (last_good - started))
                        self.latest = (token, last_good, boxes, fps)
                        if self.trt:
                            self.frame_ready.set()
                    continue
                if time.perf_counter() - last_good > 1 and not last_warning:
                    warning = 'WGC 暂无可用的新帧'
                    if self.trt and 'drops' in data:
                        warning += f"，已丢弃 {data['drops']['expired']} 个超龄帧"
                    self.report(warning)
                    last_warning = warning
                if not self.trt:
                    self.stop.wait(.002)
        finally:
            if cap is not None:
                cap.close()

    def report_interval(self, interval):
        self.report('WGC · 系统默认更新间隔' if interval is None else f'WGC · 最小更新间隔 {interval:g} ms')

    def run(self, present=None):
        overlay = None
        if present is None:
            if __package__ and '.' in __package__:
                from ..window import YoloWindow
            else:
                from window import YoloWindow
            overlay = YoloWindow(self.hwnd)
        worker = threading.Thread(target=self.worker)
        worker.start()
        previous = None
        next_report = 0
        try:
            while not self.stop.is_set() and not gui.PumpWaitingMessages():
                if self.error:
                    raise self.error
                if not gui.IsWindow(self.hwnd):
                    break
                status, origin = state(self.hwnd)
                # Focus affects stacking only. Keep drawing on the exposed game client.
                visible = origin is not None
                if not visible:
                    self.token = None
                elif self.token is None:
                    self.token = object()
                if status != previous:
                    self.report(status)
                    previous = status
                token, stamp, boxes, fps = self.latest
                now = time.perf_counter()
                fresh = token is not None and token is self.token and now-stamp < max(1, 2/self.args.fps)
                hud = f'YOLO | 目标: {len(boxes)} | 检测 {fps:.1f} FPS' if fresh else 'YOLO | 等待检测帧'
                if present is None:
                    overlay.update(visible, boxes if fresh else None)
                else:
                    present(visible, stamp, boxes if fresh else None, status)
                if visible and now >= next_report:
                    self.report(hud)
                    next_report = now + 3
                if self.backend == 'tensorrt':
                    self.frame_ready.wait(.02)
                    self.frame_ready.clear()
                else:
                    time.sleep(.02)
        finally:
            self.stop.set()
            if overlay is not None:
                overlay.close()
            if self.backend == 'tensorrt':
                # A cold engine build can take minutes and block the worker on its first reply.
                worker.join(timeout=2)
                if worker.is_alive() and self.trt and self.trt.process.poll() is None:
                    self.trt.process.terminate()
            worker.join()


def enable_dpi():
    # Physical client pixels even across monitors with different scaling.
    if not ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
        if not ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4)):
            raise RuntimeError('无法启用物理像素 DPI 模式')


def main():
    enable_dpi()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--list', action='store_true', help='list visible windows and exit')
    ap.add_argument('--title', help='exact game window title (otherwise choose by number)')
    ap.add_argument('--fps', type=int, default=MAX_FPS, help=f'inference FPS (1-{MAX_FPS}, default {MAX_FPS})')
    ap.add_argument('--conf', type=float, default=DEFAULT_CONF)
    ap.add_argument('--backend', choices=BACKENDS, default='directml', help='inference backend (default directml)')
    ap.add_argument('--max-age-ms', type=float, help='TensorRT: reject older frames before inference (default 6)')
    add_model_option(ap)
    args = ap.parse_args()
    if args.backend == 'tensorrt' and args.yolo_model == 'original':
        ap.error('TensorRT 仅支持 768 模型，请去掉 --yolo-model original 或改用 DirectML')
    if args.max_age_ms is not None and (args.backend != 'tensorrt' or not 0 < args.max_age_ms <= 1000):
        ap.error('--max-age-ms 仅用于 TensorRT，范围为 (0, 1000] ms')
    if args.max_age_ms is None:
        args.max_age_ms = DEFAULT_AGE_MS
    if not (1 <= args.fps <= MAX_FPS and 0 <= args.conf <= 1):
        ap.error(f'fps must be 1–{MAX_FPS} and confidence must be 0–1')
    items = windows()
    if args.list or not args.title:
        for i, (hwnd, title, _) in enumerate(items, 1):
            _, _, w, h = gui.GetClientRect(hwnd)
            print(f'{i:2}. [{w}x{h}] {title}')
        if args.list:
            return
        choice = input('游戏窗口编号: ').strip()
        if not choice.isdecimal() or not 1 <= int(choice) <= len(items):
            ap.error('无效编号')
        target = items[int(choice)-1]
    else:
        matches = [item for item in items if item[1] == args.title]
        if len(matches) != 1:
            ap.error('找不到唯一匹配的窗口，请去掉 --title 按编号选择')
        target = matches[0]
    if sum(item[1:] == target[1:] for item in items) != 1:
        ap.error('多个窗口的标题和类名完全相同，无法安全区分；请先关闭重复窗口')
    print('切到后台后，检测框仍跟随游戏窗口。最小化时暂停。按 Ctrl+C 退出。', flush=True)
    Live(target, args).run()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (RuntimeError, pywintypes.error) as exc:
        sys.exit(str(exc))
