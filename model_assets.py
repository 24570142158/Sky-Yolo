"""Resolve missing ONNX files without changing an existing local model."""
import argparse
from hashlib import sha256
from http.client import HTTPException
from io import BytesIO
import os
from pathlib import Path
import sys
import tempfile
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parent
ORIGINAL = ROOT / 'sky.onnx'
RGB_MODEL = ROOT / 'sky-1280x768-rgb.onnx'
ORIGINAL_URL = 'https://github.com/24570142158/Sky-yolo-models/releases/download/v1.0.0/sky.onnx'
MODULE_URL = 'https://github.com/24570142158/Sky-Yolo/releases/download/v2.0.0/SkyYolo-Module.zip'
LEGACY_SHA = '9277f27fc17fa0ca4284190e0e03027b1f73a5a72de0b5b971675ab0f2063a56'
SOURCE_SHA = '5eadb9137a0330122f72cb34c6de7d72157f9dc484a02931b3cf5fb213cc51e8'
RGB_SHA = '8d6fa6f6d5e5fbad661ad0947563013516c741a92670f266cd083946c8198416'


def build_rgb(source):
    """Adapt the eight-class YOLO26 export, keeping its trained weights intact."""
    if sha256(source).hexdigest() != SOURCE_SHA:
        raise ValueError('构建 768 模型需要匹配的八类 sky.onnx')
    try:
        import numpy as np
        import onnx
        from onnx import TensorProto, helper, numpy_helper
    except ImportError as exc:
        raise RuntimeError('请在当前环境运行 python -m pip install onnx==1.24.0') from exc

    model = onnx.load_from_string(source)
    graph = model.graph
    centers, strides = [], []
    for stride in (8, 16, 32):
        y, x = np.indices((768 // stride, 1280 // stride))
        centers.append(np.stack([x.ravel(), y.ravel()]) + 0.5)
        strides.append(np.full((1, x.size), stride))
    grid = np.concatenate(centers, axis=1)[None]
    updates = {
        '/model.10/m/m.0/attn/Constant_output_0': [1, 2, 128, 24 * 40],
        '/model.10/m/m.0/attn/Constant_3_output_0': [1, 128, 24, 40],
        '/model.23/Constant_12_output_0': grid,
        '/model.23/Constant_13_output_0': grid,
        '/model.23/Constant_15_output_0': np.concatenate(strides, axis=1),
    }
    for tensor in graph.initializer:
        if tensor.name in updates:
            values = np.asarray(updates[tensor.name], dtype=numpy_helper.to_array(tensor).dtype)
            tensor.CopyFrom(numpy_helper.from_array(values, tensor.name))

    graph.input[0].CopyFrom(helper.make_tensor_value_info('rgb', TensorProto.UINT8, [1, 720, 1280, 3]))
    graph.output[0].type.tensor_type.shape.dim[2].dim_value = grid.shape[-1]
    del graph.value_info[:]
    # The FP16 export places its input cast after the consumers.
    cast = next(node for node in graph.node if node.name == 'graph_input_cast0')
    graph.node.remove(cast)
    graph.node.insert(0, cast)
    for prop in model.metadata_props:
        if prop.key == 'imgsz':
            prop.value = '[768, 1280]'
    for name, value in [('rgb_pads', np.array([0, 0, 24, 0, 0, 0, 24, 0], dtype=np.int64)),
                        ('rgb_fill', np.float32(114)), ('rgb_scale', np.float32(1 / 255))]:
        graph.initializer.append(numpy_helper.from_array(np.asarray(value), name))
    preprocessing = [
        helper.make_node('Cast', ['rgb'], ['rgb_f32'], name='rgb_convert', to=TensorProto.FLOAT),
        helper.make_node('Transpose', ['rgb_f32'], ['rgb_chw'], perm=[0, 3, 1, 2], name='rgb_channels'),
        helper.make_node('Pad', ['rgb_chw', 'rgb_pads', 'rgb_fill'], ['rgb_pad'],
                         mode='constant', name='rgb_letterbox'),
        helper.make_node('Mul', ['rgb_pad', 'rgb_scale'], ['images'], name='rgb_normalize'),
    ]
    for node in reversed(preprocessing):
        graph.node.insert(0, node)
    model.metadata_props.add(key='capture_input', value='RGB uint8 [1,720,1280,3], top and bottom pad 24')
    onnx.checker.check_model(model, full_check=True)
    return model.SerializeToString()


def _publish(path, data, expected):
    if sha256(data).hexdigest() != expected:
        raise ValueError(f'{path.name} SHA-256 校验失败')
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        staged = Path(temp) / path.name
        staged.write_bytes(data)
        try:
            # Windows rename fails if another process has already supplied the file.
            if os.name == 'nt':
                staged.rename(path)
            else:
                os.link(staged, path)
        except FileExistsError:
            if not path.is_file():
                raise
    return path


def _read_rgb_archive(response):
    # Read just the pinned ONNX member. Never unpack code into the application.
    limit = 16 * 1024 * 1024
    data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('模块压缩包超出大小限制')
    with ZipFile(BytesIO(data)) as archive:
        name = 'yolo/' + RGB_MODEL.name
        if name not in archive.namelist():
            raise ValueError(f'模块压缩包缺少 {name}')
        with archive.open(name) as member:
            return member.read(6_000_001)


def model_path(model_name='sky.onnx'):
    path = ORIGINAL.with_name(model_name)
    if path.is_file() or path not in (ORIGINAL, RGB_MODEL):
        return path
    rgb = path == RGB_MODEL
    url, digest = (MODULE_URL, RGB_SHA) if rgb else (ORIGINAL_URL, LEGACY_SHA)
    try:
        if rgb and ORIGINAL.is_file():
            source = ORIGINAL.read_bytes()
            if sha256(source).hexdigest() == SOURCE_SHA:
                print(f'正在从 {ORIGINAL.name} 构建 {path.name}', file=sys.stderr, flush=True)
                return _publish(path, build_rgb(source), digest)
        print(f'正在下载模型 {url}', file=sys.stderr, flush=True)
        with urlopen(url, timeout=30) as response:
            data = _read_rgb_archive(response) if rgb else response.read(6_000_001)
        return _publish(path, data, digest)
    except (OSError, HTTPException, RuntimeError, ValueError, BadZipFile) as exc:
        if path.is_file():
            return path
        hint = '也可放入配套的八类 sky.onnx 后运行 python model_assets.py 768。' if rgb else ''
        raise RuntimeError(f'{path.name} 准备失败：{exc}。请从完整包复制到 {path}。{hint}') from exc


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='仅补齐缺少的 YOLO 模型')
    parser.add_argument('model', choices=['original', '768'])
    args = parser.parse_args()
    try:
        print(model_path(RGB_MODEL.name if args.model == '768' else ORIGINAL.name))
    except RuntimeError as error:
        sys.exit(str(error))
