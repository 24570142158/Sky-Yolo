# Sky-Yolo

Windows 下的《光·遇》目标检测模块。双击 `start.bat` 可在游戏窗口上显示检测框，也可以从 Python 调用 `yolo_runtime.py` 处理单帧图像。

## 选择下载版本

| 下载 | 适合的用途 |
| --- | --- |
| [SkyYolo-Module.zip](https://github.com/24570142158/Sky-Yolo/releases/latest/download/SkyYolo-Module.zip) | SkyFramework 或 Python 调用。解压到框架的 `modules/` 下，确认存在 `modules/yolo/yolo_runtime.py`。 |
| [SkyYolo-Full.zip](https://github.com/24570142158/Sky-Yolo/releases/latest/download/SkyYolo-Full.zip) | 包含模块版全部功能，另有桌面程序、命令行入口、窗口采集和可选 TensorRT 后端。 |

两种版本均包含 `yolo/` 根目录、相同的 Python 核心代码和两个八类模型。选择一个包即可。在解压后的 `yolo/` 目录按包内说明配置 Conda 环境。校验值见[发布说明](https://github.com/24570142158/Sky-Yolo/releases/latest)。GitHub 自动生成的源码压缩包不含桌面程序、TensorRT 采集 DLL 和模型。

## 独立运行

1. 解压完整独立版或使用源码目录。保留根目录的 Python 文件和 `standalone/`。离线迁移时，连同已有的 EXE、DLL 和 ONNX 模型一起复制。无需桌面模块、框架、地图或 HLoc。
2. 目标机器需要 64 位 Windows、.NET Framework 4.8、NVIDIA 显卡驱动和 Conda。在模块目录打开 Anaconda Prompt，运行 `conda env create -f environment.yml`。已有 `yolo-sky` 环境时可跳过。
3. 将游戏窗口客户区设为 **1920 × 1080**。双击 `start.bat`，按系统提示允许管理员权限。在追光的「YOLO 检测」界面选择采集窗口和推理后端，点击「启动检测」。点击「停止运行」或在主页按 Esc 停止，随后可切换后端并重新启动。

无论放在框架内还是单独复制使用，双击都会启动本地 `standalone/SkyYolo.exe`。右上角可查看预览记录，或设置界面动效、亚克力效果、窗口置顶、悬浮运行记录和悬浮性能监控。带参数启动保留命令行模式。

图形版启动检测后，默认在游戏右下角显示性能监控，每秒更新一次。可在「设置 → 悬浮性能监控」随时切换显示，检测继续运行。

- YOLO 显示检测线程实际完成的帧率和从读取画面到得到检测结果的平均耗时，包含缩放、推理和分组，不包含界面绘制。没有完成新帧时耗时显示为 `--`。
- GPU 和显存来自 NVIDIA 驱动报告的第一张 NVIDIA 显卡，CPU 为系统总占用率。无法读取的指标显示为 `--`。
- TIME 从本轮启动检测开始计时，包含加载和窗口最小化的时间。停止后清零。

## 目录与开发

| 路径 | 用途 |
| --- | --- |
| 根目录 | 框架和独立版共用的推理、设备选择、目标分组与窗口接口 |
| [standalone/](standalone/) | `desktop.py` 和 `ui_protocol.py` 处理桌面请求，`realtime.py` 负责实时检测和命令行入口 |
| [standalone/ui/](standalone/ui/) | WPF 界面源码和构建脚本 |
| [standalone/trt/](standalone/trt/) | TensorRT 推理进程、CUDA 内核和采集库 |
| [standalone/wgc_fast/](standalone/wgc_fast/) | DirectML 后端使用的窗口采集组件 |
| [docs/](docs/) | 技术文档 |

## 补齐缺失文件

以下命令在模块根目录执行。启动时只准备当前入口和推理后端需要的文件。已有的本地模型、EXE 和 DLL 会直接使用。完整包包含所需二进制文件时，运行无需 Visual Studio。

| 缺失文件 | 自动处理 | 手动恢复 |
| --- | --- | --- |
| `standalone/SkyYolo.exe` | 双击 `start.bat` 时先运行本地 WPF 构建脚本，成功后启动界面 | 安装 Visual Studio Build Tools 的 .NET 桌面开发工具及 .NET Framework 4.8 目标包，执行 `standalone\ui\build.cmd`。也可用 `start.bat --backend directml` 直接运行命令行 |
| `standalone/trt/capture.dll` | 首次使用 TensorRT 时从 `capture.cpp` 编译 | 安装 MSVC x64 和 Windows SDK 10.0.26100 或更高版本，执行 `standalone\trt\build.cmd` |
| `standalone/wgc_fast/wgc_python.dll` | DirectML 改用环境中的标准采集库，采集间隔由系统决定 | 执行 `python -m pip install wgc-python==2.1.2`，或从完整包恢复专用 DLL 以启用低延迟采集 |
| `sky-1280x768-rgb.onnx` | 优先从配套的八类 `sky.onnx` 构建。无匹配文件时下载 v2.0.0 模块包，只读取并校验 768 模型 | 在 `yolo-sky` 环境执行 `python model_assets.py 768` |
| `sky.onnx` | 选择原版或 DirectML 回退时，从原有模型仓库下载六类版本 | 执行 `python model_assets.py original`，或离线复制已有文件 |

构建 768 模型需要 `onnx`。已有环境缺少此依赖时，执行 `python -m pip install onnx==1.24.0`。模型构建和下载都会校验 SHA-256，校验成功后才写入目标位置。已有文件不会被替换。

**六类模型无法生成八类模型。** 原模型仓库 v1.0.0 的六类版本没有 `player` 和 `class0`。离线使用时可从独立版复制 768 模型，或使用配套八类原版在本地构建。使用 DirectML 的 `auto` 模式可以回退到原版。TensorRT 和显式指定的 `768` 模式需要 768 文件。

桌面和命令行模式都会实时叠加检测框、标签和目标数量。切到后台后，游戏露出的部分仍显示检测结果，其他窗口可以正常遮挡游戏和叠加层。叠加层跟随游戏窗口移动，鼠标点击可穿透。窗口最小化、隐藏或客户区尺寸不符时暂停，恢复后自动继续。

## 切换推理后端

| 界面选项 | 命令行参数 | 采集和推理 |
|---|---|---|
| DirectML（默认） | `--backend directml` | 在 `yolo-sky` 内使用原有 WGC 采集、OpenCV 和 ONNX Runtime DirectML，按 DXGI 顺序选择第一张 NVIDIA 显卡。 |
| TensorRT FP16（低延迟） | `--backend tensorrt` | 在 `yolo-trt` 子进程内使用 CUDA 设备 0 和同一显卡上的 D3D11，执行显存采集、CUDA 预处理、TensorRT、GPU NMS 和 CUDA Graph。 |

每次打开界面默认选中 DirectML。一次会话只使用一个后端，初始化失败会提示原因，停止后可以重新选择。桌面服务和命令行入口均由 `yolo-sky` 运行。只有选择 TensorRT 时才启动额外的推理进程，进程间传递控制命令、检测框和计时信息，窗口图像保留在显存中。

TensorRT 使用最新帧优先策略。每次推理完成后才取下一帧，跳过重复、倒序和超龄输入。`--max-age-ms` 默认值为 6，仅限制选帧时的帧龄。若窗口更新不连续，可试 8 或 10。性能面板记录有效读帧到分组结束的耗时，包含检测结果传输，不包含此前的帧龄和叠加层绘制。原型的对比数据见[低延迟加速方案](docs/YOLO低延迟加速方案.md)。

### 命令行

带参数运行 `start.bat` 保留命令行模式，可指定窗口标题、检测频率和置信度。未指定标题时按编号选窗，按 `Ctrl+C` 退出。

```bat
start.bat --list
start.bat --backend directml --fps 60
start.bat --backend tensorrt
start.bat --backend tensorrt --max-age-ms 8 --fps 60 --conf 0.30
start.bat --fps 20 --conf 0.30
start.bat --yolo-model original --fps 10
start.bat --title "完整游戏窗口标题"
```

独立实时检测的桌面和命令行入口默认每秒最多推理 120 帧。命令行 `--fps` 可设为 1–120，例如 `start.bat --fps 30` 可降低负载。实际检测帧率取决于游戏画面更新、图像处理和模型耗时。单张图片检测不受限制。置信度阈值为 0.25，按类别执行 NMS，IoU 阈值为 0.50。

DirectML 优先加载 [wgc_fast](standalone/wgc_fast/) 下的本地 x64 DLL，基于 [wgc-python 2.1.2](https://github.com/XuanChenxuan/wgc_python/tree/e73d70d3ed17057c041f44e48ae9469820aeb397) 修改，保留 [MIT 许可证](standalone/wgc_fast/LICENSE)。创建采集会话时尝试将 `MinUpdateInterval` 设为 1 ms，日志显示实际读回的间隔。不支持该属性时使用系统默认值。框架的导航、观测和性能测试仍使用各自原有的采集配置。

### TensorRT 可选安装

本机已有 `yolo-trt` 和采集 DLL 时可直接选择 TensorRT。新机器完成上方 `yolo-sky` 配置后，在模块目录的 Anaconda Prompt 中执行以下命令。

```bat
conda create -n yolo-trt python=3.11 pip -y
conda activate yolo-trt
set "SKY_YOLO_TRT_PYTHON=%CONDA_PREFIX%\python.exe"
standalone\trt\install-trt.cmd
```

启动时按 `SKY_YOLO_TRT_PYTHON`、`CUDA_PY`、`yolo-sky` 同级目录、Conda 环境注册表文件的顺序查找解释器。自定义路径可在启动前设置 `SKY_YOLO_TRT_PYTHON`。请保留整个 [standalone/trt](standalone/trt/) 目录和其中的 `capture.dll`。若要重编译 DLL，可用 MSVC x64 和 Windows SDK 10.0.26100 或更新版本执行 `standalone\trt\build.cmd`。

首次使用可能需要数分钟构建引擎，之后复用 `standalone/trt/build/` 下的缓存。迁移到其他电脑时请排除该缓存。驱动更新后若加载失败，在 `yolo-trt` 环境中运行 `python -B standalone\trt\engine.py --rebuild`。只加载本机生成的引擎。

## 模型

实时检测和单图检测默认使用同目录的 `sky-1280x768-rgb.onnx`。模型接收 RGB uint8 `[1, 720, 1280, 3]`，在 GPU 上下各填充 24 像素并归一化，输出坐标还原到 1280×720。DirectML 自动模式在加载或首次推理失败时回退到原版，可用 `--yolo-model 768` 或 `--yolo-model original` 强制选择版本。TensorRT 仅支持 768 模型，接受 `auto` 和 `768`，遇到 `original` 会明确报错。

原版文件名 `sky.onnx` 对应两种权重。离线复制时注意区分版本。可在 PowerShell 中用 `Get-FileHash .\sky.onnx` 检查。下表列出 SHA-256 的前 12 位，完整校验值见 [model_assets.py](model_assets.py)。

| 版本 | SHA-256 前缀 | 用途 |
| --- | --- | --- |
| [六类 sky.onnx](https://github.com/24570142158/Sky-yolo-models/releases/download/v1.0.0/sky.onnx) | `9277f27fc17f` | 原版推理、DirectML 回退 |
| 八类 sky.onnx | `5eadb9137a03` | 原版推理、本地构建 768 模型 |
| 八类 sky-1280x768-rgb.onnx | `8d6fa6f6d5e5` | DirectML 和 TensorRT 实时推理 |

原版模型输入为 RGB Float32 `[1, 3, 1280, 1280]`，像素值归一化至 0–1。原版处理 1280 × 720 画面时上下各补 280 像素，填充值为 114。输出通道数为 4 加上类别数，以各模型的 names 元数据为准。

| ID | 标签 | 目标 |
| --- | --- | --- |
| 0 | `small_red_candle` | 小红蜡烛 |
| 1 | `big_red_candle` | 大红蜡烛 |
| 2 | `gold_people` | 小金人 |
| 3 | `season_candle` | 季节蜡烛 |
| 4 | `Interaction` | 交互标志 |
| 5 | `fire_candle` | 火焰蜡烛 |
| 6 | `player` | 玩家 |
| 7 | `class0` | 未命名类别 |

## Python 接口

在本目录中使用以下示例。框架通过 `from modules.yolo.yolo_runtime import load_yolo` 调用同一接口。模型路径相对于模块文件解析，与当前工作目录无关。框架的 `YoloAdapter` 也默认使用 DirectML，旧的 CPU 和 OpenVINO 路径仍可通过 `backend='cpu'` 或 `backend='openvino'` 指定。

```python
import cv2
from yolo_runtime import load_yolo

model = load_yolo()  # auto，可选 '768' 或 'original'
for box in model.predict(cv2.imread('example.jpg')):
    print(box['label'], box['score'], box['xyxy'])
```

`predict()` 接受 OpenCV BGR 图像，检测框按原图坐标返回。框架实时采集使用 `predict_rgb(frame)`，输入为 720×1280×3 的 RGB uint8 数组，检测框按 1280×720 坐标返回。

## 许可

项目源码使用 [GPL v3](LICENSE)。专用 WGC 采集组件附有 [MIT 许可证](standalone/wgc_fast/LICENSE)。独立版内的两个 ONNX 模型元数据均标明 AGPL-3.0，参见 [AGPL-3.0 许可文本](https://www.gnu.org/licenses/agpl-3.0.html)。
