"""YOLO selection shared by the framework worker and the YOLO-only window."""
import ast

if __package__:
    from .model_assets import RGB_MODEL, model_path
else:
    from model_assets import RGB_MODEL, model_path


YOLO_FPS = 30
YOLO_MODELS = ('auto', '768', 'original')


def add_model_option(parser):
    parser.add_argument('--yolo-model', choices=YOLO_MODELS, default='auto',
                        help='auto: prefer 768 and fall back to the original model on startup')


def next_deadline(previous, now, fps):
    """Keep the cadence through small wake-up delays, without banking missed frames."""
    period = 1 / fps
    if not previous or now - previous >= period / 2:
        return now + period
    return previous + period


class RgbDetector:
    """The ONNX graph takes raw 720p RGB and pads 24 rows on each side."""

    def __init__(self, index, adapter):
        import onnxruntime as ort
        if __package__:
            from .detect import decode
        else:
            from detect import decode

        model_path(RGB_MODEL.name)
        options = ort.SessionOptions()
        options.enable_mem_pattern = False
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.intra_op_num_threads = 1
        options.add_session_config_entry('session.disable_cpu_ep_fallback', '1')
        self.session = ort.InferenceSession(str(RGB_MODEL), options,
                                            providers=[('DmlExecutionProvider', {'device_id': index})])
        self.session.disable_fallback()
        if self.session.get_providers()[0] != 'DmlExecutionProvider':
            raise RuntimeError('DirectML is unavailable')
        inp, = self.session.get_inputs()
        out, = self.session.get_outputs()
        metadata = self.session.get_modelmeta().custom_metadata_map
        self.names = ast.literal_eval(metadata['names'])
        if (inp.type != 'tensor(uint8)' or inp.shape != [1, 720, 1280, 3]
                or ast.literal_eval(metadata['imgsz']) != [768, 1280]
                or out.shape != [1, 4 + len(self.names), 20160]):
            raise ValueError('Expected a 1280x768 YOLO model with 720p RGB input')
        self.input_name = inp.name
        self.decode = decode
        self.device_name = f'DirectML {index}: {adapter} | {RGB_MODEL.name} | RGB uint8, GPU preprocessing'

    def predict_rgb(self, image, conf=0.25, iou=0.50):
        raw, = self.session.run(None, {self.input_name: image[None]})
        return self.decode(raw, self.names, (0, 24, 1., 1.), image.shape, conf, iou)

    def predict(self, image, conf=0.25, iou=0.50):
        """Accept an arbitrary BGR still and return boxes in its original coordinates."""
        import cv2
        h, w = image.shape[:2]
        scale = min(1280 / w, 720 / h)
        width, height = max(1, round(w * scale)), max(1, round(h * scale))
        left, top = (1280 - width) // 2, (720 - height) // 2
        resized = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        padded = cv2.copyMakeBorder(rgb, top, 720 - height - top, left, 1280 - width - left,
                                    cv2.BORDER_CONSTANT, value=(114, 114, 114))
        raw, = self.session.run(None, {self.input_name: padded[None]})
        transform = (left, top + 24, width / w, height / h)
        return self.decode(raw, self.names, transform, image.shape, conf, iou)


class OriginalDetector:
    def __init__(self, index):
        if __package__:
            from .detect import DirectMLDetector
        else:
            from detect import DirectMLDetector

        self.model = DirectMLDetector('sky.onnx', str(index))
        self.names = self.model.names
        self.device_name = f'{self.model.device_name} | sky.onnx input {self.model.input_shape}'

    def predict_rgb(self, image, conf=0.25, iou=0.50):
        import cv2
        return self.model.predict(cv2.cvtColor(image, cv2.COLOR_RGB2BGR), conf=conf, iou=iou)

    def predict(self, image, conf=0.25, iou=0.50):
        return self.model.predict(image, conf=conf, iou=iou)


def load_yolo(variant='auto', device='auto'):
    if __package__:
        from .dxgi import adapters
    else:
        from dxgi import adapters

    if variant not in YOLO_MODELS:
        raise ValueError(f'Unknown YOLO model: {variant}')
    available = adapters()
    nvidia = [index for index, (_, vendor) in available.items() if vendor == 0x10de]
    index = next(iter(nvidia), None) if device == 'auto' else int(device)
    if index not in nvidia:
        raise RuntimeError(f'YOLO requires an NVIDIA GPU; available adapters: {available}')
    if variant == 'original':
        return OriginalDetector(index)
    try:
        import numpy as np
        model = RgbDetector(index, available[index][0])
        # Some DirectML errors only surface on first execution. Resolve the
        # model before publishing labels or handing any result to navigation.
        model.predict_rgb(np.zeros((720, 1280, 3), dtype=np.uint8))
        return model
    except Exception as error:
        if variant != 'auto':
            raise
        reason = f'{type(error).__name__}: {error}'
    # Release any failed session before allocating the original on a small GPU.
    model = None
    model = OriginalDetector(index)
    model.device_name += f' | 768 fallback: {reason}'
    return model
