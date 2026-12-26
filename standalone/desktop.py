"""Local YOLO desktop service. Run with yolo-sky from any working directory."""
import ctypes
from ctypes import wintypes
from collections import Counter
import threading
import time
import uuid
from types import SimpleNamespace

import win32api
import win32con
import win32gui as gui

if __package__:
    from .monitor import run_monitor
    from .realtime import BACKENDS, DEFAULT_AGE_MS, DEFAULT_CONF, MAX_FPS, SMALL, SOURCE, Live, enable_dpi, windows
    from .ui_protocol import ApiError, Server, main, value
else:
    from monitor import run_monitor
    from realtime import BACKENDS, DEFAULT_AGE_MS, DEFAULT_CONF, MAX_FPS, SMALL, SOURCE, Live, enable_dpi, windows
    from ui_protocol import ApiError, Server, main, value

if __package__ and '.' in __package__:
    from ..yolo_runtime import YOLO_MODELS
else:
    from yolo_runtime import YOLO_MODELS


def geometry(hwnd):
    try:
        x, y = gui.ClientToScreen(hwnd, (0, 0))
        _, _, width, height = gui.GetClientRect(hwnd)
        monitor = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
        dx, dy = wintypes.UINT(), wintypes.UINT()
        result = ctypes.windll.shcore.GetDpiForMonitor(
            wintypes.HANDLE(int(monitor)), 0, ctypes.byref(dx), ctypes.byref(dy))
        return dict(x=x, y=y, width=width, height=height, dpi=dx.value if result == 0 else 96,
                    visible=bool(gui.IsWindowVisible(hwnd)), minimized=bool(gui.IsIconic(hwnd)))
    except (OSError, gui.error):
        return None


class WindowList:
    def __init__(self):
        self.items = {}

    def list(self):
        targets = windows()
        counts = Counter(item[1:] for item in targets)
        self.items.clear()
        result = []
        for target in targets:
            hwnd, title, cls = target
            bounds = geometry(hwnd)
            if not bounds:
                continue
            token = uuid.uuid4().hex
            self.items[token] = target
            reason = None
            if bounds['minimized']:
                reason = 'MINIMIZED'
            elif (bounds['width'], bounds['height']) != SOURCE:
                reason = 'INVALID_RESOLUTION'
            elif counts[title, cls] != 1:
                reason = 'AMBIGUOUS_WINDOW'
            result.append(dict(window_id=token, title=title, class_name=cls, is_game=cls == 'TgcMainWindow',
                               foreground=gui.GetForegroundWindow() == hwnd, capturable=reason is None,
                               reason=reason, width=bounds['width'], height=bounds['height']))
        return result

    def select(self, token):
        target = self.items.get(token)
        current = windows()
        if target not in current:
            raise ApiError('WINDOW_NOT_FOUND', '窗口已关闭或发生变化，请刷新窗口列表')
        if sum(item[1:] == target[1:] for item in current) != 1:
            raise ApiError('WINDOW_NOT_CAPTURABLE', '请关闭重复窗口后重新选择')
        hwnd, title, cls = target
        bounds = geometry(hwnd)
        if not bounds or bounds['minimized'] or (bounds['width'], bounds['height']) != SOURCE:
            raise ApiError('WINDOW_NOT_CAPTURABLE', '请选择可用的 1920×1080 游戏窗口')
        return dict(window_id=token, title=title, class_name=cls, **bounds), target


class YoloSession:
    def __init__(self, api, params):
        self.api = api
        self.id = uuid.uuid4().hex
        value(params, 'mode', choices=('yolo',))
        self.window, target = api.windows.select(value(params, 'window_id'))
        runtime = params.get('runtime', {})
        variant = value(runtime, 'yolo_model', default='auto', choices=YOLO_MODELS)
        backend = value(runtime, 'backend', default='directml', choices=BACKENDS)
        if backend == 'tensorrt' and variant == 'original':
            raise ApiError('INVALID_PARAMS', 'TensorRT 仅支持 768 模型')
        age = runtime.get('max_age_ms', DEFAULT_AGE_MS)
        if type(age) not in (int, float) or not 0 < age <= 1000 or (
                backend != 'tensorrt' and 'max_age_ms' in runtime):
            raise ApiError('INVALID_PARAMS', 'max_age_ms 仅用于 TensorRT，范围为 (0, 1000] ms')
        args = SimpleNamespace(fps=MAX_FPS, conf=DEFAULT_CONF, yolo_model=variant,
                               backend=backend, max_age_ms=age)
        self.live = Live(target, args, self.log)
        self.thread = threading.Thread(target=self.run, name='YoloLive')
        self.state = 'idle'
        self.stop_reason = self.last_geometry = self.last_status = self.last_stamp = None

    def emit(self, name, **data):
        self.api.event(name, self.id, data)

    def log(self, message):
        self.emit('log.message', level='info', component='yolo', message=message)

    def state_to(self, state):
        previous, self.state = self.state, state
        self.emit('session.state_changed', previous=previous, state=state)

    def stop(self, reason):
        if not self.stop_reason:
            self.stop_reason = reason
            self.live.stop.set()
            self.state_to('stopping')
        return dict(session_id=self.id, state=self.state)

    def run(self):
        monitor = None
        try:
            with self.api.lock:
                if self.stop_reason:
                    return
                self.state_to('loading')
                self.emit('window.changed', window=dict(self.window, hwnd=self.live.hwnd))
                if 'performance.sample' in self.api.subscriptions:
                    monitor = threading.Thread(target=run_monitor, args=(self.live, self.emit), name='YoloMonitor')
                    monitor.start()
            self.live.run(self.present)
        except Exception as exc:
            with self.api.lock:
                if not self.stop_reason:
                    self.emit('system.error', fatal=True, error=ApiError('YOLO_ERROR', str(exc)).error)
                    self.stop('error')
        finally:
            self.live.stop.set()
            if monitor and monitor.is_alive():
                monitor.join()
            with self.api.lock:
                self.stop('window_closed')
                self.state_to('idle')
                self.emit('session.stopped', reason=self.stop_reason)
                self.api.session = None

    def present(self, visible, stamp, boxes, status):
        bounds = geometry(self.live.hwnd)
        if not bounds:
            return
        bounds['visible'] = visible and bounds['visible']
        with self.api.lock:
            if self.stop_reason:
                return
            if bounds != self.last_geometry:
                self.last_geometry = bounds
                self.emit('window.geometry_changed', window_id=self.window['window_id'], **bounds)
            if boxes is not None and self.state == 'loading':
                self.state_to('running')
            if self.state == 'loading' and boxes is None and bounds['minimized']:
                status = '窗口已最小化，请还原后继续检测'
            if (self.state == 'running' or not visible) and status != self.last_status:
                self.last_status = status
                self.emit('task.progress', message=status)
            # The UI poll can run faster than inference. Never renew an old frame.
            stamp = stamp if boxes is not None else None
            if stamp != self.last_stamp:
                self.last_stamp = stamp
                captured = int((time.time() - (time.perf_counter() - stamp)) * 1000) if stamp else 0
                self.emit('yolo.result', captured_at_ms=captured, width=SMALL[0], height=SMALL[1],
                          detections=boxes or [])


class YoloServer(Server):
    session_type = YoloSession
    window_type = WindowList


if __name__ == '__main__':
    enable_dpi()
    main(YoloServer)
