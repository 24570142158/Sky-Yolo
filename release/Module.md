# Sky-Yolo 模块版

适用于 SkyFramework 和 Python 项目。包内包含八类 `sky.onnx` 和 `sky-1280x768-rgb.onnx`，可离线加载模型。需要桌面界面、窗口采集、命令行或 TensorRT 独立检测时，下载[完整版](https://github.com/24570142158/Sky-Yolo/releases/latest/download/SkyYolo-Full.zip)。

## 安装

1. 将 `yolo/` 放入框架的 `modules/` 目录，确认文件路径为 `modules/yolo/yolo_runtime.py`。已有本地改动时请先备份。
2. 在 Windows x64 上安装 NVIDIA 显卡驱动和 Conda。使用 Anaconda Prompt 切换到解压后的 `yolo/` 目录。
3. 执行 `conda env create -f environment.yml`，再执行 `conda activate yolo-sky`。已有环境可使用 `conda env update -n yolo-sky -f environment.yml`。

## 调用

在框架根目录执行以下 Python 代码。独立使用时，将 `yolo/` 的上级目录加入 Python 搜索路径，改用 `from yolo.yolo_runtime import load_yolo`。

```python
import numpy as np
from modules.yolo.yolo_runtime import load_yolo

detector = load_yolo('768')
frame = np.zeros((720, 1280, 3), dtype=np.uint8)
print(detector.device_name)
print(detector.predict_rgb(frame))
```

`predict_rgb` 接收 1280 × 720 的 RGB uint8 画面。`predict` 接收 OpenCV BGR 图像，返回原图坐标下的检测框、标签和置信度。两者都使用 DirectML。可选模型为 `auto`、`768` 和 `original`。

## 恢复模型

在 `yolo/` 目录执行 `python model_assets.py 768` 可从配套八类原版构建缺失的 768 模型，或从 v2.0.0 模块包提取并验证该模型。恢复八类 `sky.onnx` 请从本压缩包重新复制。旧模型仓库提供的六类版本不含玩家类别。

## 许可

项目源码使用 [GPL v3](LICENSE)。两个模型的元数据均标明 [AGPL-3.0](LICENSE-AGPL-3.0.txt)。
