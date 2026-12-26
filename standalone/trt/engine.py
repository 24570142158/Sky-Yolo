"""Build or run one fixed-shape TensorRT engine, without ONNX Runtime fallback."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sys
import sysconfig
from time import perf_counter

import torch
import onnx

HERE = Path(__file__).resolve().parent
BUILD = HERE / 'build'
DEPS = Path(sysconfig.get_path('platlib'))
if __package__ and __package__.count('.') >= 2:
    from ...model_assets import RGB_MODEL, model_path
else:
    sys.path.insert(0, str(HERE.parents[1]))
    from model_assets import RGB_MODEL, model_path

# Resolve both DLL directories from this interpreter, without a project wheel override.
DLL_DIRS = [DEPS/'tensorrt_libs', Path(torch.__file__).parent/'lib']
if not DLL_DIRS[0].is_dir():
    raise RuntimeError('TensorRT is missing in this environment. Run install-trt.cmd for yolo-trt.')
_handles = [os.add_dll_directory(str(d)) for d in DLL_DIRS]
os.environ['PATH'] = os.pathsep.join([*map(str, DLL_DIRS), os.environ['PATH']])
import tensorrt_bindings as trt

LOGGER = trt.Logger(trt.Logger.WARNING)
INPUT = (1,720,1280,3)
OUTPUT = (1,12,20160)


def identity():
    props = torch.cuda.get_device_properties(0)
    return dict(onnx_sha256=hashlib.sha256(RGB_MODEL.read_bytes()).hexdigest(),
                gpu=props.name, sm=f'{props.major}{props.minor}', tensorrt=trt.__version__,
                precision='fp16', workspace_mib=512, optimization_level=3)


def build_plan(info):
    builder = trt.Builder(LOGGER)
    network = builder.create_network(0)
    parser = trt.OnnxParser(network, LOGGER)
    if not parser.parse(RGB_MODEL.read_bytes()):
        raise RuntimeError('\n'.join(str(parser.get_error(i)) for i in range(parser.num_errors)))
    config = builder.create_builder_config()
    config.set_memory_pool_limit(trt.MemoryPoolType.WORKSPACE, info['workspace_mib'] << 20)
    config.set_flag(trt.BuilderFlag.FP16)
    config.clear_flag(trt.BuilderFlag.TF32)
    config.builder_optimization_level = info['optimization_level']
    config.profiling_verbosity = trt.ProfilingVerbosity.DETAILED
    print('Building TensorRT FP16 plan', info, flush=True)
    start = perf_counter()
    blob = builder.build_serialized_network(network, config)
    if blob is None:
        raise RuntimeError('TensorRT failed to build the engine')
    print(f'Built {len(bytes(blob)):,} bytes in {perf_counter()-start:.1f}s', flush=True)
    return bytes(blob)


def inspect_engine(engine):
    inspector = engine.create_engine_inspector()
    layers = json.loads(inspector.get_engine_information(trt.LayerInformationFormat.JSON))['Layers']
    formats = Counter()
    half_conv = 0
    for layer in layers:
        types = [v.get('Format/Datatype','') for v in layer.get('Outputs',[])]
        formats.update(types)
        if 'conv' in layer['LayerType'].lower() and any(
                'half' in t.lower() or 'fp16' in t.lower() for t in types):
            half_conv += 1
    return dict(layers=len(layers), half_conv_layers=half_conv, output_formats=dict(formats))


def load_engine(rebuild=False):
    model_path(RGB_MODEL.name)
    BUILD.mkdir(exist_ok=True)
    info = identity()
    key = hashlib.sha256(json.dumps(info, sort_keys=True).encode()).hexdigest()[:16]
    path = BUILD / f'yolo-{key}.plan'
    fresh = rebuild or not path.exists()
    blob = build_plan(info) if fresh else path.read_bytes()
    runtime = trt.Runtime(LOGGER)
    engine = runtime.deserialize_cuda_engine(blob)
    if engine is None:
        raise RuntimeError('Failed to load TensorRT plan. Run standalone/trt/engine.py --rebuild')
    names = [engine.get_tensor_name(i) for i in range(engine.num_io_tensors)]
    if len(names) != 2:
        raise RuntimeError(f'Unexpected TensorRT I/O: {names}')
    inp, = [n for n in names if engine.get_tensor_mode(n) == trt.TensorIOMode.INPUT]
    out, = [n for n in names if engine.get_tensor_mode(n) == trt.TensorIOMode.OUTPUT]
    for name, shape, dtype in ((inp, INPUT, trt.uint8), (out, OUTPUT, trt.float32)):
        if (tuple(engine.get_tensor_shape(name)) != shape or engine.get_tensor_dtype(name) != dtype
                or engine.get_tensor_format(name) != trt.TensorFormat.LINEAR
                or engine.get_tensor_location(name) != trt.TensorLocation.DEVICE):
            raise RuntimeError(f'Unexpected engine layout for {name}')
    info.update(plan=path.name, plan_sha256=hashlib.sha256(blob).hexdigest(),
                **inspect_engine(engine))
    if fresh:
        temp = path.with_suffix(f'.{os.getpid()}.tmp')
        temp.write_bytes(blob)
        temp.replace(path)
        path.with_suffix('.json').write_text(json.dumps(info,indent=2), encoding='utf-8')
    return runtime, engine, inp, out, info


if __name__ == '__main__':
    runtime, engine, inp, out, info = load_engine('--rebuild' in sys.argv)
    print(json.dumps(info,indent=2))
    del engine, runtime
