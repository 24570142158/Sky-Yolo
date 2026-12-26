using System;
using System.Collections;
using System.Collections.Generic;
using Zhuiguang.Models;
using Zhuiguang.Rendering;
using Zhuiguang.Services;
using Json = System.Collections.Generic.Dictionary<string, object>;

namespace Zhuiguang.ViewModels
{
    internal sealed class HomeViewModel : ObservableObject, IDisposable
    {
        private readonly YoloClient client;
        private readonly SettingsViewModel settings;
        private readonly HistoryViewModel history;
        private OverlayController overlays;
        private string sessionId, error, status = "正在连接检测服务…";
        private bool busy;
        private WindowInfo selected;
        private string backend = "directml";
        private List<WindowInfo> windows;

        public RelayCommand ToggleRun { get; }
        public RelayCommand RefreshWindows { get; }
        public bool Connected { get; private set; }
        public bool Preview => sessionId != null;
        public bool CanEdit => Connected && !busy && !Preview;
        public string StartLabel => !Connected ? (busy ? "连接中…" : "重新连接") : Preview ? "停止运行" : "启动检测";
        public string Status { get => status; private set => Set(ref status, value); }
        public List<WindowInfo> Windows => windows;
        public string Backend
        {
            get => backend;
            set { if (value == "directml" || value == "tensorrt") Set(ref backend, value); }
        }
        private string BackendLabel => Backend == "tensorrt" ? "TensorRT FP16" : "DirectML";
        public WindowInfo SelectedWindow
        {
            get => selected;
            set { if (Set(ref selected, value)) ToggleRun.Refresh(); }
        }

        internal HomeViewModel(YoloClient client, SettingsViewModel settings, HistoryViewModel history)
        {
            this.client = client;
            this.settings = settings;
            this.history = history;
            ToggleRun = new RelayCommand(Toggle, () => !busy && (!Connected || Preview || selected?.Capturable == true));
            RefreshWindows = new RelayCommand(LoadWindows, () => CanEdit);
            client.EventReceived += Receive;
            client.RequestFailed += failure => Fail((string)failure["message"]);
            client.Failed += Disconnect;
            client.Exited += code => Disconnect($"检测服务已退出（{code}），请检查 yolo-sky 环境");
            settings.PropertyChanged += (s,e) => {
                if (e.PropertyName == nameof(settings.ShowConsole)) overlays?.ShowConsole(settings.ShowConsole);
                if (e.PropertyName == nameof(settings.ShowMonitor)) overlays?.ShowMonitor(settings.ShowMonitor);
            };
        }

        private void SetBusy(bool value)
        {
            busy = value;
            Notify(nameof(Connected));
            Notify(nameof(Preview));
            Notify(nameof(CanEdit));
            Notify(nameof(StartLabel));
            ToggleRun.Refresh();
            RefreshWindows.Refresh();
        }

        internal void Connect()
        {
            if (busy || Connected) return;
            SetBusy(true);
            Status = "正在连接检测服务…";
            try { client.Start(); }
            catch (Exception ex) { Disconnect(ex.Message); }
        }

        private void LoadWindows()
        {
            SetBusy(true);
            SelectedWindow = null;
            Status = "正在查找采集窗口…";
            client.Send("window.list", null, result => {
                var items = new List<WindowInfo>();
                foreach (Json item in (IList)result["windows"])
                {
                    string title = $"{item["title"]}  ·  {item["width"]}×{item["height"]}";
                    items.Add(new WindowInfo((string)item["window_id"], title, (bool)item["capturable"]));
                }
                Set(ref windows, items, nameof(Windows));
                Status = items.Count == 0 ? "没有可选窗口，请打开游戏后刷新" :
                    items.Exists(w => w.Capturable) ? "请选择 1920×1080 窗口后启动" :
                    "请还原窗口并将客户区设为 1920×1080 后刷新";
                SetBusy(false);
            });
        }

        private void Toggle()
        {
            if (!Connected) { Connect(); return; }
            SetBusy(true);
            if (Preview)
            {
                Status = "正在停止检测…";
                client.Send("session.stop", new { session_id = sessionId });
                return;
            }
            error = null;
            Status = "正在检查采集窗口…";
            var target = selected;
            // Let the low-latency stream deliver each new frame without the default 30 Hz throttle.
            var subscriptions = new[] { new { @event = "yolo.result", max_fps = Backend == "tensorrt" ? 120 : 30 } };
            client.Send("event.subscribe", new { subscriptions });
            client.Send("session.start", new { mode = "yolo", window_id = target.Id, runtime = new { backend = Backend } }, result => {
                sessionId = (string)result["session_id"];
                overlays = new OverlayController(settings.Acrylic, settings.ShowConsole, settings.ShowMonitor);
                history.Add("启动检测  ·  " + BackendLabel + "  ·  " + target.Title);
                SetBusy(false);
            });
        }

        private void Receive(Json message)
        {
            string name = (string)message["event"];
            var data = (Json)message["data"];
            if (name == "system.ready")
            {
                var subscriptions = new[] {
                    new { @event = "yolo.result", max_fps = 30 },
                    new { @event = "window.geometry_changed", max_fps = 30 },
                    new { @event = "performance.sample", max_fps = 1 },
                    new { @event = "log.message", max_fps = 10 }
                };
                client.Send("event.subscribe", new { subscriptions }, result => {
                    Connected = true;
                    LoadWindows();
                });
                return;
            }
            if (!Preview || (string)message["session_id"] != sessionId) return;
            switch (name)
            {
                case "window.changed": overlays.Attach((Json)data["window"]); break;
                case "window.geometry_changed": overlays.Geometry(data); break;
                case "yolo.result": overlays.Yolo(data); break;
                case "performance.sample": overlays.Sample(data); break;
                case "log.message": overlays.Log((string)data["message"]); break;
                case "task.progress": Status = (string)data["message"]; break;
                case "session.state_changed":
                    if ((string)data["state"] == "loading") Status = Backend == "tensorrt"
                        ? "正在加载 TensorRT FP16，首次构建引擎可能需要数分钟…" : "正在加载 DirectML 模型…";
                    if ((string)data["state"] == "stopping") SetBusy(true);
                    break;
                case "system.error":
                    error = (string)((Json)data["error"])["message"];
                    history.Add(error);
                    break;
                case "session.stopped":
                    history.Add("停止检测  ·  " + selected?.Title);
                    CloseOverlay();
                    Status = error ?? "已停止，可再次启动";
                    SetBusy(false);
                    break;
            }
        }

        private void Fail(string message)
        {
            Status = message;
            history.Add(message);
            SetBusy(false);
        }

        private void Disconnect(string message)
        {
            Connected = false;
            Dispose();
            Fail(message);
        }

        private void CloseOverlay()
        {
            overlays?.Dispose();
            overlays = null;
            sessionId = null;
        }

        public void Dispose()
        {
            CloseOverlay();
            client.Shutdown();
        }
    }
}
