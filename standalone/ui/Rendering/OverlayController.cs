using System;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;
using Json = System.Collections.Generic.Dictionary<string, object>;

namespace Zhuiguang.Rendering
{
    internal sealed class OverlayController : IDisposable
    {
        private readonly GameLayer boxes, count, console, monitor;
        private readonly PerformanceView performance = new PerformanceView();
        private readonly DetectionView detections = new DetectionView();
        private readonly TextBlock badge = Text("YOLO · 正在加载",14), lines = Text("",14);
        private readonly Queue<string> history = new Queue<string>();
        private readonly DispatcherTimer timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(33) };
        private IntPtr game;
        private int x, y, width, height, dpi = 96;
        private bool visible, logs, monitoring, closed;
        private long boxesUntil;
        private static long Now => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();

        private static TextBlock Text(string text, double size) => new TextBlock {
            Text = text, FontSize = size, VerticalAlignment = VerticalAlignment.Center,
            TextTrimming = TextTrimming.CharacterEllipsis };

        private static Brush BrushOf(string key) => (Brush)Application.Current.FindResource(key);
        private static readonly Brush Edge = new SolidColorBrush(Color.FromRgb(202,219,239));

        private static GameLayer Panel(string title, FrameworkElement body, bool acrylic)
        {
            var background = ((SolidColorBrush)BrushOf("Panel")).Color;
            background.A = acrylic ? (byte)174 : (byte)212;
            var border = new Border { CornerRadius = (CornerRadius)Application.Current.FindResource("WindowCorners"),
                BorderBrush = Edge, BorderThickness = new Thickness(1),
                Background = new SolidColorBrush(background), Child = body };
            return new GameLayer(title,border);
        }

        private static Grid Card(string title, TextBlock body)
        {
            var layout = new Grid();
            layout.Children.Add(new Border { Background = BrushOf("Blue"), Width = 4,
                HorizontalAlignment = HorizontalAlignment.Left, Margin = new Thickness(-1,15,0,15) });
            var heading = Text(title,15);
            heading.FontWeight = FontWeights.SemiBold;
            heading.VerticalAlignment = VerticalAlignment.Top;
            heading.Margin = new Thickness(17,10,17,0);
            layout.Children.Add(heading);
            var subtitle = Text("运行输出",13);
            subtitle.Foreground = BrushOf("Muted");
            subtitle.HorizontalAlignment = HorizontalAlignment.Right;
            subtitle.VerticalAlignment = VerticalAlignment.Top;
            subtitle.Margin = new Thickness(0,11,17,0);
            layout.Children.Add(subtitle);
            layout.Children.Add(new Border { Background = Edge, Height = 1, VerticalAlignment = VerticalAlignment.Top,
                Margin = new Thickness(17,39,17,0) });
            body.VerticalAlignment = VerticalAlignment.Top;
            body.Margin = new Thickness(17,45,17,7);
            layout.Children.Add(body);
            return layout;
        }

        internal OverlayController(bool acrylic, bool showLogs, bool showMonitor)
        {
            logs = showLogs;
            monitoring = showMonitor;
            monitor = new GameLayer("性能监控", performance);
            boxes = new GameLayer("YOLO 检测框", detections);
            badge.FontWeight = FontWeights.SemiBold;
            var counter = new Grid();
            counter.Children.Add(new Border { Background = BrushOf("Blue"), Width = 3, Height = 12,
                HorizontalAlignment = HorizontalAlignment.Left, Margin = new Thickness(9,0,0,0) });
            counter.Children.Add(new Viewbox { Child = badge, Margin = new Thickness(19,0,5,0),
                StretchDirection = StretchDirection.DownOnly, HorizontalAlignment = HorizontalAlignment.Left });
            count = Panel("检测状态",counter,acrylic);
            lines.LineHeight = 20;
            lines.LineStackingStrategy = LineStackingStrategy.BlockLineHeight;
            console = Panel("控制台",Card("追光 · 控制台",lines),acrylic);
            timer.Tick += Tick;
            timer.Start();
        }

        internal void ShowConsole(bool enabled) { logs = enabled; Place(); }
        internal void ShowMonitor(bool enabled) { monitoring = enabled; Place(); }
        internal void Sample(Json data) => performance.Sample(data);

        internal void Attach(Json window) { game = new IntPtr(Convert.ToInt64(window["hwnd"])); }

        internal void Geometry(Json data)
        {
            x = Convert.ToInt32(data["x"]); y = Convert.ToInt32(data["y"]);
            width = Convert.ToInt32(data["width"]); height = Convert.ToInt32(data["height"]);
            dpi = Math.Max(1,Convert.ToInt32(data["dpi"]));
            visible = (bool)data["visible"] && !(bool)data["minimized"];
            Place();
        }

        internal void Log(string message)
        {
            history.Enqueue(message.Replace('\r',' ').Replace('\n',' '));
            while (history.Count > 6) history.Dequeue();
            lines.Text = string.Join("\n", history);
        }

        private int Px(double n) => (int)Math.Round(n*dpi/96.0);

        private void Place()
        {
            if (closed || game == IntPtr.Zero) return;
            bool show = visible && width > 0 && height > 0 && GameLayer.IsWindowVisible(game) && !GameLayer.IsIconic(game);
            bool foreground = GameLayer.GetForegroundWindow() == game;
            var below = game;
            void Layer(GameLayer layer, bool enabled, int left, int top, int w, int h)
            {
                if (!show || !enabled || width < w || height < h)
                {
                    if (layer.IsVisible) layer.Hide();
                    return;
                }
                layer.Place(below,foreground,x+Math.Max(0,Math.Min(left,width-w)),y+Math.Max(0,Math.Min(top,height-h)),w,h);
                below = layer.Handle;
            }
            Layer(boxes,true,0,0,width,height);
            Layer(count,true,Px(12),Px(12),Px(166),Px(30));
            Layer(console,logs,Px(18),height-Px(196),Px(368),Px(178));
            Layer(monitor,monitoring,width-Px(18)-Px(244),height-Px(18)-Px(142),Px(244),Px(142));
        }

        internal void Yolo(Json data)
        {
            long captured = data == null ? 0 : Convert.ToInt64(data["captured_at_ms"]);
            boxesUntil = captured + 1000;
            if (boxesUntil <= Now) { data = null; boxesUntil = 0; }
            int total = detections.Update(data);
            badge.Text = data == null ? "YOLO · 等待检测" : $"YOLO · {total} 个目标";
        }

        private void Tick(object sender, EventArgs e)
        {
            if (boxesUntil != 0 && boxesUntil <= Now) Yolo(null);
            Place(); // Window stacking can change even when the client rectangle stays fixed.
        }

        public void Dispose()
        {
            if (closed) return;
            closed = true;
            timer.Stop();
            foreach (var layer in new[] {boxes,count,console,monitor}) layer.Release();
        }
    }
}
