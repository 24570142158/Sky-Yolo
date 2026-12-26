"""YOLO-owned click-through detection window."""
import os
from pathlib import Path

import win32api as api
import win32con as C
import win32gui as gui

YOLO_GREEN = api.RGB(48, 240, 115)
YOLO_ORANGE = api.RGB(255, 152, 0)

# The standalone launch has no framework layer manager or acrylic panels.
if __package__ == 'modules.yolo' and (Path(__file__).resolve().parents[2] / 'tools/game_layer.py').is_file():
    from tools.game_layer import GameLayer, Layer, client_bounds
    from tools.window_primitives import (
        BLACK, BLUE, INK, WHITE, OVERLAY_STYLE, PanelSurface, AcrylicPanel,
        ink_table, make_font,
    )

    class DetectionBadge(AcrylicPanel):
        def __init__(self, target):
            self.count = None
            super().__init__('追光检测状态', 166, 30, target, Layer.COUNT, (12, 12))
            self.offset = (self.px(12), self.px(12))

        def draw(self):
            self.fill((10, 9, 13, 21), BLUE)
            title = 'YOLO · 等待检测' if self.count is None else f'YOLO · {self.count} 个目标'
            self.text(title, (20, 0, 160, 30), 14, weight=600)
else:
    DetectionBadge = None
    BLACK, INK, WHITE = 0, api.RGB(29, 44, 67), api.RGB(255, 255, 255)
    OVERLAY_STYLE = C.WS_EX_LAYERED | C.WS_EX_TRANSPARENT | C.WS_EX_NOACTIVATE | C.WS_EX_TOOLWINDOW

    def client_bounds(target):
        if not gui.IsWindowVisible(target) or gui.IsIconic(target):
            return None
        return (*gui.ClientToScreen(target, (0, 0)), *gui.GetClientRect(target)[2:])

    def _topmost(hwnd):
        return bool(gui.GetWindowLong(hwnd, C.GWL_EXSTYLE) & C.WS_EX_TOPMOST)

    def _place_overlay(hwnd, target, bounds):
        # The portable version has just one window. Recheck stacking even when
        # the client hasn't moved, without activating or repositioning the game.
        foreground = gui.GetForegroundWindow() == target
        pinned = foreground or _topmost(target)
        flags = C.SWP_NOACTIVATE | C.SWP_NOOWNERZORDER
        if _topmost(hwnd) != pinned:
            gui.SetWindowPos(hwnd, C.HWND_TOPMOST if pinned else C.HWND_NOTOPMOST, *bounds, flags)
        above = target
        # The Z order can change while walking hidden IME and helper windows.
        seen = set()
        while above not in seen:
            seen.add(above)
            above = gui.GetWindow(above, C.GW_HWNDPREV)
            if not above or above == hwnd or gui.IsWindowVisible(above):
                break
        else:
            return
        if above == hwnd:
            x, y, w, h = bounds
            if gui.IsWindowVisible(hwnd) and gui.GetWindowRect(hwnd) == (x, y, x + w, y + h):
                return
            flags |= C.SWP_NOZORDER
        elif not above or _topmost(above) != pinned:
            above = C.HWND_TOPMOST if pinned else C.HWND_TOP
        gui.SetWindowPos(hwnd, above, *bounds, flags | C.SWP_SHOWWINDOW)

    def make_font(size, weight):
        font = gui.LOGFONT()
        font.lfFaceName = 'Microsoft YaHei UI'
        font.lfHeight, font.lfWeight = -size, weight
        font.lfQuality = C.ANTIALIASED_QUALITY
        return gui.CreateFontIndirect(font)


class YoloWindow:
    """Click-through YOLO overlay for the selected game window."""

    def __init__(self, target):
        self.target = target
        self.count = None
        self.lines = []
        self.monitor = api.MonitorFromWindow(target, C.MONITOR_DEFAULTTONEAREST)
        self.badge = DetectionBadge(target) if DetectionBadge else None
        self.box = gui.CreatePen(C.PS_SOLID, 2, YOLO_GREEN)
        self.locked_box = gui.CreatePen(C.PS_SOLID, 2, YOLO_ORANGE)
        self.label_font = make_font(self.px(14), 600)
        wc = gui.WNDCLASS()
        wc.hInstance = api.GetModuleHandle(None)
        wc.lpszClassName = f'SkyYoloOverlay_{os.getpid()}'
        wc.lpfnWndProc = self.proc
        self.atom = gui.RegisterClass(wc)
        self.hwnd = gui.CreateWindowEx(OVERLAY_STYLE, self.atom, '追光检测叠加层', C.WS_POPUP,
                                       0, 0, 0, 0, 0, 0, wc.hInstance, None)
        gui.SetLayeredWindowAttributes(self.hwnd, BLACK, 255, C.LWA_COLORKEY)
        self.bounds = None
        self.layer = GameLayer(self.hwnd, target, Layer.BOXES) if self.badge else None

    def px(self, size):
        return self.badge.px(size) if self.badge else size

    def proc(self, hwnd, msg, wp, lp):
        if msg == C.WM_NCHITTEST:
            return C.HTTRANSPARENT
        if msg == C.WM_MOUSEACTIVATE:
            return C.MA_NOACTIVATE
        if msg == C.WM_ERASEBKGND:
            return 1
        if msg == C.WM_PAINT:
            dc, ps = gui.BeginPaint(hwnd)
            old_pen = gui.SelectObject(dc, self.box)
            old_brush = gui.SelectObject(dc, gui.GetStockObject(C.NULL_BRUSH))
            old_font = gui.SelectObject(dc, self.label_font)
            try:
                client = gui.GetClientRect(hwnd)
                gui.FillRect(dc, client, gui.GetStockObject(C.BLACK_BRUSH))
                gui.SetBkMode(dc, C.TRANSPARENT)
                px = self.px
                flags = C.DT_SINGLELINE | C.DT_VCENTER | C.DT_NOPREFIX
                if self.badge is None:
                    title = 'YOLO · 等待检测' if self.count is None else f'YOLO · {self.count} 个目标'
                    gui.SetTextColor(dc, YOLO_GREEN)
                    gui.DrawText(dc, title, -1, (12, 12, client[2], 36), flags)
                for (x, y, r, b), label, locked in self.lines:
                    if r > x and b > y:
                        gui.SelectObject(dc, self.locked_box if locked else self.box)
                        gui.Rectangle(dc, x, y, r + 1, b + 1)
                    # Match DetectionView's DPI-scaled offsets and one-pixel outline.
                    width, _ = gui.GetTextExtentPoint32(dc, label)
                    left = max(1, min(x + px(4), client[2] - width - 1))
                    top = y - px(22) if y >= px(22) else y + px(2)
                    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (0, 0)):
                        rect = (left + dx, top + dy, client[2], top + px(21) + dy)
                        gui.SetTextColor(dc, INK if dx or dy else WHITE)
                        gui.DrawText(dc, label, -1, rect, flags)
            finally:
                gui.SelectObject(dc, old_font)
                gui.SelectObject(dc, old_brush)
                gui.SelectObject(dc, old_pen)
                gui.EndPaint(hwnd, ps)
            return 0
        return gui.DefWindowProc(hwnd, msg, wp, lp)

    def update(self, enabled, detections):
        gui.PumpWaitingMessages()
        target = self.target
        bounds = client_bounds(target) if enabled else None
        if not bounds:
            if self.bounds is not None:
                if self.layer:
                    self.layer.place(None)
                    self.badge.layer.place(None)
                else:
                    gui.ShowWindow(self.hwnd, C.SW_HIDE)
                self.bounds = None
            return
        _, _, w, h = bounds
        lines = [(tuple(round(v * (h / 720 if i % 2 else w / 1280)) for i, v in enumerate(d['xyxy'])),
                  f"{d['label']}  {d['score']:.2f}", d.get('locked', False)) for d in detections or ()]
        lines.sort(key=lambda line: line[2])  # Paint the locked outline last.
        changed = bounds != self.bounds
        count = None if detections is None else len(lines)
        redraw = changed or lines != self.lines or self.count != count
        self.count = count
        self.bounds, self.lines = bounds, lines
        if changed and self.badge:
            monitor = api.MonitorFromWindow(target, C.MONITOR_DEFAULTTONEAREST)
            if int(monitor) != int(self.monitor):
                self.monitor = monitor
                self.badge.close()
                self.badge = DetectionBadge(target)
                gui.DeleteObject(self.label_font)
                self.label_font = make_font(self.px(14), 600)
        if self.layer:
            if changed or self.badge.count != count:
                self.badge.count = count
                self.badge.render()
            redraw = self.layer.place(bounds) or redraw
            self.badge.sync()
        else:
            try:
                _place_overlay(self.hwnd, target, bounds)
            except gui.error as exc:
                # A covering window may disappear before SetWindowPos. Retry next tick.
                if exc.winerror != 1400:  # ERROR_INVALID_WINDOW_HANDLE
                    raise
        if redraw:
            gui.InvalidateRect(self.hwnd, None, False)
            gui.UpdateWindow(self.hwnd)

    def close(self):
        if self.layer:
            self.layer.close()
        gui.DestroyWindow(self.hwnd)
        gui.UnregisterClass(self.atom, api.GetModuleHandle(None))
        if self.badge:
            self.badge.close()
        gui.DeleteObject(self.box)
        gui.DeleteObject(self.locked_box)
        gui.DeleteObject(self.label_font)


Overlay = YoloWindow
