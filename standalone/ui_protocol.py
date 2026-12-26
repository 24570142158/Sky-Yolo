"""Small JSON Lines transport shared by the bundled UI and the --yolo client."""
import ctypes
import json
import math
import os
import queue
import sys
import threading
import time
from collections import OrderedDict


class ApiError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.error = dict(code=code, message=str(message), details={})


def value(obj, key, default=None, choices=None):
    item = obj.get(key, default) if isinstance(obj, dict) else None
    if not isinstance(item, str) or not item.strip() or choices and item not in choices:
        raise ApiError('INVALID_PARAMS', f'参数无效或缺失：{key}')
    return item


class Server:
    methods = ('system.capabilities', 'system.shutdown', 'event.subscribe', 'window.list',
               'session.start', 'session.stop')
    rates = {'yolo.result': 30, 'window.geometry_changed': 30, 'log.message': 10, 'performance.sample': 1}

    def __init__(self):
        self.lock = threading.RLock()
        self.windows = self.window_type()
        self.session = None
        self.closing = False
        self.seq = 0
        self.subscriptions = {}
        self.next_emit = {}
        self.pending = OrderedDict()
        self.ready = threading.Event()

    def event(self, name, sid, data):
        with self.lock:
            if name in self.rates and name not in self.subscriptions:
                return
            if name == 'session.stopped':
                for stream in self.rates:
                    self.pending.pop(stream, None)
            # Coalesce high-frequency frames, but preserve every session transition.
            key = name if name in self.rates else object()
            self.pending[key] = dict(type='event', event=name, session_id=sid,
                                     timestamp=time.time_ns() // 1000000, data=data)
            self.ready.set()

    def drain(self):
        with self.lock:
            now = time.monotonic()
            messages = []
            for key, message in list(self.pending.items()):
                if key in self.subscriptions:
                    if now < self.next_emit.get(key, 0):
                        continue
                    self.next_emit[key] = now + 1 / self.subscriptions[key]
                self.pending.pop(key)
                self.seq += 1
                messages.append(dict(message, seq=self.seq))
            self.ready.clear()
            return messages

    def dispatch(self, method, params):
        if method == 'system.capabilities':
            return dict(methods=self.methods, optional_events=list(self.rates), renderers=['client'])
        if method == 'system.shutdown':
            self.closing = True
            if self.session:
                self.session.stop('shutdown')
            return dict(state='shutting_down')
        if method == 'event.subscribe':
            entries = params.get('subscriptions')
            if not isinstance(entries, list) or not entries:
                raise ApiError('INVALID_PARAMS', '缺少订阅列表')
            updates = {}
            for item in entries:
                name = value(item, 'event', choices=self.rates)
                fps = item.get('max_fps', self.rates[name])
                if type(fps) not in (int, float) or not math.isfinite(fps) or fps <= 0:
                    raise ApiError('INVALID_PARAMS', '订阅帧率无效')
                updates[name] = fps
            self.subscriptions.update(updates)
            if self.session and 'window.geometry_changed' in updates:
                self.session.last_geometry = None
            return dict(subscriptions=[dict(event=k, max_fps=v) for k, v in self.subscriptions.items()])
        if method == 'window.list':
            return dict(windows=self.windows.list())
        if method == 'session.start':
            if self.session:
                raise ApiError('SESSION_ALREADY_RUNNING', '请先结束当前检测')
            session = self.session_type(self, params)
            self.next_emit.clear()
            # The new thread acquires our lock before publishing its first event.
            session.thread.start()
            self.session = session
            session.state_to('starting')
            return dict(session_id=session.id, state=session.state)
        if method == 'session.stop':
            if not self.session:
                raise ApiError('SESSION_NOT_RUNNING', '没有正在运行的检测')
            if value(params, 'session_id') != self.session.id:
                raise ApiError('SESSION_MISMATCH', '会话编号已经过期')
            return self.session.stop('requested')
        raise ApiError('METHOD_NOT_FOUND', 'YOLO 独立版不支持此操作')

    def receive(self, line):
        request_id = None
        try:
            request = json.loads(line.decode('utf-8'))
            request_id = value(request, 'id')
            params = request.get('params', {})
            if request.get('type') != 'request' or not isinstance(params, dict):
                raise ApiError('INVALID_PARAMS', '请求格式无效')
            with self.lock:
                result = self.dispatch(value(request, 'method'), params)
            return dict(type='response', id=request_id, success=True, result=result)
        except ApiError as exc:
            error = exc.error
        except ValueError as exc:
            error = ApiError('INVALID_JSON', str(exc)).error
        except Exception as exc:
            error = ApiError('YOLO_ERROR', str(exc)).error
        return dict(type='response', id=request_id, success=False, error=error)


def main(server_type):
    # Keep a WinRT apartment alive across repeated WGC start/stop cycles.
    combase = ctypes.WinDLL('combase')
    if combase.RoInitialize(1) < 0:
        raise RuntimeError('无法初始化 Windows 图形采集')
    try:
        _serve(server_type())
    finally:
        combase.RoUninitialize()


def _serve(server):
    # Keep native library diagnostics off the JSON pipe. The reader owns its
    # descriptor so an idle stdin cannot block interpreter shutdown.
    source = os.fdopen(os.dup(sys.stdin.fileno()), 'rb')
    wire = os.fdopen(os.dup(sys.stdout.fileno()), 'wb', buffering=0)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.stdout = sys.__stdout__ = sys.stderr
    inbox = queue.Queue(128)

    def read_requests():
        try:
            for line in source:
                if line.strip():
                    inbox.put(line)
                    server.ready.set()
        finally:
            inbox.put(None)
            server.ready.set()

    def send(message):
        data = json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        remaining = memoryview((data + '\n').encode('utf-8', 'backslashreplace'))
        while remaining:
            written = wire.write(remaining)
            if not written:
                raise BrokenPipeError()
            remaining = remaining[written:]

    threading.Thread(target=read_requests, daemon=True).start()
    server.event('system.ready', None, dict(protocol_version='1.1'))
    try:
        while not server.closing:
            # Write acknowledgements before events produced by the same request.
            for event in server.drain():
                send(event)
            try:
                line = inbox.get_nowait()
            except queue.Empty:
                server.ready.wait(.01)
                continue
            if line is None:
                break
            send(server.receive(line))
    except BrokenPipeError:
        pass
    finally:
        with server.lock:
            session = server.session
            if session:
                session.stop('disconnected')
        if session:
            session.thread.join()
        wire.close()
