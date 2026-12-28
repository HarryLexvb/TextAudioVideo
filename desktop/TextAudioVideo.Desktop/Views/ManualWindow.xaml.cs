using Microsoft.Win32;
using System.Windows;
using System.Windows.Controls;
using TextAudioVideo.Desktop.Services;
using TextAudioVideo.Desktop.ViewModels;
namespace TextAudioVideo.Desktop.Views;

public partial class ManualWindow : Window
{
    public ManualWindow(Func<object, Task> submit)
    {
        InitializeComponent();
        var model = new ManualModeViewModel(submit);
        model.Submitted += (_, _) => Close();
        DataContext = model;
    }
    private void Browse_Click(object sender, RoutedEventArgs e)
    {
        var (target, filter) = ((Button)sender).Tag.ToString() switch
        {
            "image" => (ImagePath, $"{LocalizationService.Text("FilePicker.Images")}|*.jpg;*.jpeg;*.png;*.webp;*.bmp"),
            "text" => (TextPath, $"{LocalizationService.Text("FilePicker.Text")}|*.txt"),
            "audio" => (AudioPath, $"{LocalizationService.Text("FilePicker.Audio")}|*.mp3;*.wav;*.m4a;*.ogg;*.aac;*.flac"),
            _ => (FontPath, $"{LocalizationService.Text("FilePicker.Fonts")}|*.ttf;*.otf")
        };
        var dialog = new OpenFileDialog { Filter = filter };
        if (dialog.ShowDialog(this) == true)
        { target.Text = dialog.FileName; target.GetBindingExpression(TextBox.TextProperty)?.UpdateSource(); }
    }
    private void Close_Click(object sender, RoutedEventArgs e) => Close();
}
