using System;

namespace Zhuiguang.Models
{
    internal sealed class WindowInfo
    {
        public string Id { get; }
        public string Title { get; }
        public bool Capturable { get; }
        internal WindowInfo(string id, string title, bool capturable)
        {
            Id = id;
            Title = title;
            Capturable = capturable;
        }
    }

    internal sealed class HistoryEntry
    {
        public string Time { get; } = DateTime.Now.ToString("HH:mm:ss");
        public string Description { get; }
        internal HistoryEntry(string description) { Description = description; }
    }
}
