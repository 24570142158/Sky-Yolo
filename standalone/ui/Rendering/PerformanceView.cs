using System;
using System.Collections.Generic;
using System.Globalization;
using System.Windows;
using System.Windows.Media;
using Json = System.Collections.Generic.Dictionary<string, object>;

namespace Zhuiguang.Rendering
{
    // Only glyphs and their outlines are painted. The GameLayer passes all input through.
    internal sealed class PerformanceView : FrameworkElement
    {
        private static readonly Typeface Face = new Typeface(new FontFamily("Consolas"),
            FontStyles.Normal, FontWeights.Bold, FontStretches.Normal);
        private static readonly Pen Outline = new Pen(Brushes.Black, 3) { LineJoin = PenLineJoin.Round };
        private readonly List<KeyValuePair<string,Brush>> rows = new List<KeyValuePair<string,Brush>>();
        private void Add(string line, Brush color) => rows.Add(new KeyValuePair<string,Brush>(line,color));

        internal PerformanceView()
        {
            Add("LIVE MONITOR", Brushes.White);
            Add("YOLO              WARMUP", Brushes.SpringGreen);
        }

        internal void Sample(Json data)
        {
            rows.Clear();
            Add("LIVE MONITOR", Brushes.White);
            var model = (Json)data["yolo"];
            string ms = model["latency"] == null ? "--" : Convert.ToDouble(model["latency"]).ToString("0.0");
            Add($"YOLO  {Convert.ToDouble(model["fps"]),5:0.0} FPS {ms,6} ms", Brushes.SpringGreen);
            string gpu = data.TryGetValue("gpu", out var usage) ? usage + "%" : "--";
            string memory = data.TryGetValue("memory", out var vram) ? (string)vram : "--";
            Add($"GPU   {gpu,5} {memory,12}", Brushes.Orange);
            string cpu = data.TryGetValue("cpu", out var percent) ? percent + "%" : "--";
            Add($"CPU   {cpu,5}", Brushes.Violet);
            int seconds = (int)Convert.ToDouble(data["elapsed"]);
            Add($"TIME            {seconds / 3600:00}:{seconds / 60 % 60:00}:{seconds % 60:00}", Brushes.White);
            InvalidateVisual();
        }

        protected override void OnRender(DrawingContext dc)
        {
            double y = ActualHeight - 23 * rows.Count;
            double dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
            foreach (var line in rows)
            {
                var text = new FormattedText(line.Key, CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
                    Face, 17, line.Value, dpi);
                var glyphs = text.BuildGeometry(new Point(4,y));
                dc.DrawGeometry(null, Outline, glyphs);
                dc.DrawGeometry(line.Value, null, glyphs);
                y += 23;
            }
        }
    }
}
