using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using Zhuiguang.ViewModels;

namespace Zhuiguang
{
    public partial class HomeView : UserControl
    {
        public HomeView()
        {
            InitializeComponent();
        }

        private bool Animated => (DataContext as ShellViewModel)?.Settings.Motion == true;

        private void HoverStart(object sender, MouseEventArgs e)
        {
            var from = StartShift.Y;
            var to = Animated && Start.IsMouseOver ? -2 : 0;
            StartShift.Y = to;
            StartShift.BeginAnimation(TranslateTransform.YProperty, Animated ? Transitions.Create(from, to, 150) : null);
        }
    }
}
