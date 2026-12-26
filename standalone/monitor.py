"""Sample worker totals and machine load independently of the UI frame rate."""
import ctypes
from ctypes import wintypes
import time


class Resources:
    """Best-effort system CPU and first NVIDIA adapter readings, during live detection."""
    def __init__(self):
        self.previous = None
        self.nvml = None
        self.device = ctypes.c_void_p()
        try:
            lib = ctypes.WinDLL('nvml.dll', winmode=0x800)  # System32
            if lib.nvmlInit_v2() == 0:
                self.nvml = lib
                if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self.device)):
                    self.close()
        except (OSError, AttributeError):
            self.close()

    def close(self):
        if self.nvml:
            self.nvml.nvmlShutdown()
            self.nvml = None

    def read(self):
        stats = {}
        idle, kernel, user = (ctypes.c_uint64() for _ in range(3))
        if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            total = kernel.value + user.value
            if self.previous and total > self.previous[0]:
                stats['cpu'] = round(100 * (1 - (idle.value - self.previous[1]) / (total - self.previous[0])))
            self.previous = total, idle.value
        if self.nvml:
            usage = (wintypes.UINT * 2)()
            memory = (ctypes.c_uint64 * 3)()
            try:
                if not self.nvml.nvmlDeviceGetUtilizationRates(self.device, usage):
                    stats['gpu'] = usage[0]
                if not self.nvml.nvmlDeviceGetMemoryInfo(self.device, memory):
                    stats['memory'] = f'{memory[2] / 2**30:.1f}/{memory[0] / 2**30:g} GB'
            except (AttributeError, OSError):
                self.close()
        return stats


def run_monitor(live, emit):
    # Only the inference thread updates this immutable pair. Read it once per
    # sample, including frames skipped by the slower desktop transport.
    started = previous = time.perf_counter()
    count, work = live.totals
    resources = Resources()
    try:
        resources.read()
        while not live.stop.wait(1):
            now = time.perf_counter()
            total, seconds = live.totals
            frames = total - count
            emit('performance.sample', elapsed=now - started,
                 yolo=dict(fps=frames / (now - previous),
                           latency=1000 * (seconds - work) / frames if frames else None),
                 **resources.read())
            previous, count, work = now, total, seconds
    finally:
        resources.close()
