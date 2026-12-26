"""Single-stream TensorRT, CUDA Graph and compact GPU NMS results."""
import ast
import ctypes as c
import numpy as np
import torch
from gpu import P, call, compile_kernel, driver, ref
from engine import INPUT, OUTPUT, RGB_MODEL, load_engine, onnx

N = OUTPUT[-1]
PREFIX = 256


class Nms:
    def __init__(self, module, raw, stream, confidence):
        self.stream = stream
        self.raw = raw
        self.sizes = torch.empty(8, dtype=torch.int32, device='cuda')
        self.keys = torch.empty((8,N), dtype=torch.int64, device='cuda')
        self.packed = torch.empty((N+1,7), dtype=torch.float32, device='cuda')
        self.host = torch.empty((PREFIX+1,7), dtype=torch.float32, pin_memory=True)
        self.array = self.host.numpy()
        self.extra_copies = 0
        self.ptrs = [P(x.data_ptr()) for x in (raw,self.sizes,self.keys,self.packed)]
        self.confidence = c.c_float(confidence)
        pointers = [c.addressof(x) for x in self.ptrs]
        self.filter_args = (P * 4)(*pointers[:3], c.addressof(self.confidence))
        self.greedy_args = (P * 4)(*pointers)
        self.kernels = []
        for name, blocks in ((b'filter',(N+255)//256),(b'greedy',8)):
            fn = P()
            call(driver.cuModuleGetFunction,ref(fn),module,name)
            self.kernels.append((fn, blocks, self.filter_args if name == b'filter' else self.greedy_args))

    def enqueue(self):
        # Called on self.stream, both during warm-up and graph capture.
        self.sizes.zero_()
        self.packed[0].zero_()
        for fn, blocks, args in self.kernels:
            call(driver.cuLaunchKernel,fn,blocks,1,1,256,1,1,0,
                 P(self.stream.cuda_stream),args,None)
        self.host.copy_(self.packed[:PREFIX+1], non_blocking=True)

    def results(self, names):
        # Only read pinned memory after the slot completion event.
        count = int(self.array.view(np.int32)[0,0])
        if not 0 <= count <= N:
            raise RuntimeError(f'Invalid GPU NMS count {count}')
        rows = self.array[1:count+1].tolist()
        if count > PREFIX:
            self.extra_copies += 1
            with torch.cuda.stream(self.stream):
                rows.extend(self.packed[PREFIX+1:count+1].cpu().tolist())
        rows.sort(key=lambda x: (-x[0],x[1],x[2]))
        return [dict(class_id=int(cls), label=names[int(cls)], score=score, xyxy=xyxy)
                for score,cls,_,*xyxy in rows]


class Pipeline:
    def __init__(self, confidence):
        self.runtime, self.engine, inp, out, self.info = load_engine()
        labels = {p.key: p.value for p in onnx.load(RGB_MODEL).metadata_props}
        self.names = ast.literal_eval(labels['names'])
        self.device_name = torch.cuda.get_device_name(0)
        self.stream = torch.cuda.Stream()
        self.module = compile_kernel('nms.cu')
        self.graph = torch.cuda.CUDAGraph()
        try:
            self.context = self.engine.create_execution_context()
            if self.context is None:
                raise RuntimeError('TensorRT context creation failed')
            with torch.cuda.stream(self.stream):
                self.image = torch.zeros(INPUT, device='cuda', dtype=torch.uint8)
                self.raw = torch.empty(OUTPUT, device='cuda', dtype=torch.float32)
                self.nms = Nms(self.module, self.raw, self.stream, confidence)
                for name, tensor in ((inp, self.image), (out, self.raw)):
                    if not self.context.set_tensor_address(name, tensor.data_ptr()):
                        raise RuntimeError('TensorRT binding failed: ' + name)
                for _ in range(3):
                    self.enqueue()
            self.stream.synchronize()
            with torch.cuda.graph(self.graph, stream=self.stream, capture_error_mode='thread_local'):
                self.enqueue()
        except BaseException:
            self.close()
            raise

    def enqueue(self):
        if not self.context.execute_async_v3(self.stream.cuda_stream):
            raise RuntimeError('TensorRT enqueue failed')
        self.nms.enqueue()

    def read(self, capture):
        with torch.cuda.stream(self.stream):
            if capture.read(self.image) is None:
                return None
            self.graph.replay()
        self.stream.synchronize()
        return self.nms.results(self.names)

    def close(self):
        self.stream.synchronize()
        self.graph.reset()
        self.context = None
        call(driver.cuModuleUnload, self.module)
        self.engine = None
        self.runtime = None
