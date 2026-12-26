"""GPU worker only. Use CUDA libraries bundled with the installed cu12 PyTorch."""
import ctypes as c
from pathlib import Path
import torch

HERE = Path(__file__).resolve().parent
LIB = Path(torch.__file__).parent / 'lib'
P, ref = c.c_void_p, c.byref
driver = c.WinDLL('nvcuda.dll')
rt = c.WinDLL(str(LIB / 'cudart64_12.dll'))
rtc = c.WinDLL(str(LIB / 'nvrtc64_120_0.dll'))
rt.cudaGetErrorString.restype = c.c_char_p
rtc.nvrtcGetErrorString.restype = c.c_char_p


def call(fn, *args):
    code = fn(*args)
    if not code:
        return
    if fn.__name__.startswith('cuda'):
        reason = rt.cudaGetErrorString(code)
    elif fn.__name__.startswith('nvrtc'):
        reason = rtc.nvrtcGetErrorString(code)
    else:
        message = c.c_char_p()
        driver.cuGetErrorString(code, ref(message))
        reason = message.value
    raise RuntimeError(f'{fn.__name__} failed ({code}): {reason}')


def compile_kernel(source='resize.cu'):
    program = P()
    call(rtc.nvrtcCreateProgram, ref(program), (HERE/source).read_bytes(),
         source.encode(), 0, None, None)
    try:
        major, minor = torch.cuda.get_device_capability()
        options = (c.c_char_p * 1)(f'--gpu-architecture=compute_{major}{minor}'.encode())
        size = c.c_size_t()
        if rtc.nvrtcCompileProgram(program, len(options), options):
            call(rtc.nvrtcGetProgramLogSize, program, ref(size))
            log = c.create_string_buffer(size.value)
            call(rtc.nvrtcGetProgramLog, program, log)
            raise RuntimeError(log.value.decode())
        call(rtc.nvrtcGetPTXSize, program, ref(size))
        ptx = c.create_string_buffer(size.value)
        call(rtc.nvrtcGetPTX, program, ptx)
        module = P()
        call(driver.cuModuleLoadData, ref(module), ptx)
        return module
    finally:
        call(rtc.nvrtcDestroyProgram, ref(program))


class GeometryChanged(Exception):
    """The window moved between capture sizes. Reopen WGC on the next valid read."""


class GpuCapture:
    """One registered D3D11 texture, mapped on the inference stream."""
    def __init__(self, hwnd, stream, max_age_ms):
        self.stream = stream
        self.handle = P(stream.cuda_stream)
        self.lib = c.CDLL(str(HERE / 'capture.dll'))
        self.lib.last_error.restype = c.c_char_p
        self.resource = P()
        self.module = None
        self.stamp = c.c_int64()
        self.bgra = torch.empty((1080, 1920, 4), device='cuda', dtype=torch.uint8)
        self.src, self.dst = P(self.bgra.data_ptr()), P()
        self.params = (P * 2)(c.addressof(self.src), c.addressof(self.dst))
        luid, mask = c.create_string_buffer(8), c.c_uint()
        call(driver.cuDeviceGetLuid, luid, ref(mask), torch.cuda.current_device())
        try:
            self.module = compile_kernel()
            self.kernel = P()
            call(driver.cuModuleGetFunction, ref(self.kernel), self.module, b'area_rgb')
            texture, ticks = P(), c.c_int64()
            self.check(self.lib.start(P(hwnd), luid, ref(texture), ref(ticks)))
            self.interval = ticks.value / 10000 if ticks.value >= 0 else None
            call(rt.cudaGraphicsD3D11RegisterResource, ref(self.resource), texture, 0)
            call(rt.cudaGraphicsResourceSetMapFlags, self.resource, 1)  # read only
            self.check(self.lib.enable_latest(c.c_double(max_age_ms)))
        except BaseException:
            self.close()
            raise

    def check(self, status):
        if status == -2:
            raise GeometryChanged
        if status < 0:
            raise RuntimeError(self.lib.last_error().decode())
        return status

    def wait_frame(self, ms=50):
        return self.check(self.lib.wait_frame(c.c_uint32(ms)))

    def drops(self):
        counts = (c.c_int64 * 3)()
        self.lib.drop_counts(counts)
        return dict(zip(('replaced', 'expired', 'duplicate'), counts))

    def read(self, out):
        self.dst.value = out.data_ptr()
        if not self.check(self.lib.acquire(ref(self.stamp))):
            return None
        array = P()
        call(rt.cudaGraphicsMapResources, 1, ref(self.resource), self.handle)
        try:
            call(rt.cudaGraphicsSubResourceGetMappedArray, ref(array), self.resource, 0, 0)
            # CUDA array -> linear BGRA, device to device only.
            pitch = c.c_size_t(1920 * 4)
            call(rt.cudaMemcpy2DFromArrayAsync, self.src, pitch, array, c.c_size_t(0),
                 c.c_size_t(0), pitch, c.c_size_t(1080), 3, self.handle)
        finally:
            call(rt.cudaGraphicsUnmapResources, 1, ref(self.resource), self.handle)
        call(driver.cuLaunchKernel, self.kernel, 40, 90, 1, 32, 8, 1, 0,
             self.handle, self.params, None)
        return out

    def close(self):
        try:
            self.stream.synchronize()
            if self.resource:
                call(rt.cudaGraphicsUnregisterResource, self.resource)
                self.resource = P()
            if self.module:
                call(driver.cuModuleUnload, self.module)
                self.module = None
        finally:
            self.lib.stop()
