using System;
using Zhuiguang.Services;

namespace Zhuiguang.ViewModels
{
    internal enum ShellPage { Home, History, Settings }

    internal sealed class ShellViewModel : ObservableObject, IDisposable
    {
        public HomeViewModel Home { get; }
        public SettingsViewModel Settings { get; }
        public HistoryViewModel History { get; } = new HistoryViewModel();
        public RelayCommand OpenHistory { get; }
        public RelayCommand OpenSettings { get; }
        public RelayCommand GoHome { get; }
        public RelayCommand Escape { get; }
        private ShellPage page;
        public ShellPage Page => page;
        public bool IsHome => page == ShellPage.Home;
        public bool IsDetail => !IsHome;
        public bool IsHistory => page == ShellPage.History;
        public bool IsSettings => page == ShellPage.Settings;
        public string PageTitle => IsHistory ? "预览记录" : "设置";

        internal ShellViewModel(YoloClient client, bool motion)
        {
            Settings = new SettingsViewModel(motion);
            Home = new HomeViewModel(client, Settings, History);
            OpenHistory = new RelayCommand(() => Show(ShellPage.History));
            OpenSettings = new RelayCommand(() => Show(ShellPage.Settings));
            GoHome = new RelayCommand(() => Show(ShellPage.Home));
            Escape = new RelayCommand(() => {
                if (!IsHome) Show(ShellPage.Home);
                else if (Home.Preview) Home.ToggleRun.Execute(null);
            });
        }

        private void Show(ShellPage next)
        {
            if (!Set(ref page, next, nameof(Page))) return;
            Notify(nameof(IsHome));
            Notify(nameof(IsDetail));
            Notify(nameof(IsHistory));
            Notify(nameof(IsSettings));
            Notify(nameof(PageTitle));
        }

        public void Dispose() => Home.Dispose();
    }
}
