namespace Zhuiguang.ViewModels
{
    internal sealed class SettingsViewModel : ObservableObject
    {
        private bool motion, pinned;
        private bool acrylic = true, acrylicSupported = true, showConsole = true, showMonitor = true;

        internal SettingsViewModel(bool motion) { this.motion = motion; }

        public bool Motion { get => motion; set => Set(ref motion, value); }
        public bool Pinned { get => pinned; set => Set(ref pinned, value); }
        public bool ShowConsole { get => showConsole; set => Set(ref showConsole, value); }
        public bool ShowMonitor { get => showMonitor; set => Set(ref showMonitor, value); }
        public bool Acrylic { get => acrylic; set => Set(ref acrylic, value && AcrylicSupported); }
        public bool AcrylicSupported => acrylicSupported;
        public string AcrylicLabel => AcrylicSupported ? "系统亚克力" : "系统亚克力（当前系统不支持）";

        internal void DisableAcrylic()
        {
            acrylicSupported = false;
            Acrylic = false;
            Notify(nameof(AcrylicSupported));
            Notify(nameof(AcrylicLabel));
        }
    }
}
