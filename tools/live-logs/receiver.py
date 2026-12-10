"""Python + native WinUI 3 receiver; the phone only needs this computer's IP."""
from __future__ import annotations
import os
from pathlib import Path
import queue
import threading
from collector import Collector, tailscale_ip
from win32more import asyncui
from win32more.winui3 import XamlApplication
from win32more.Microsoft.UI.Xaml import Window, FrameworkElement, DispatcherTimer
from win32more.Microsoft.UI.Xaml.Controls import TextBlock, TextBox, Button, Border
from win32more.Microsoft.UI.Xaml.Markup import XamlReader
from win32more.Windows.Foundation import TimeSpan
from win32more.Windows.Graphics import SizeInt32
from win32more.Windows.ApplicationModel.DataTransfer import Clipboard, DataPackage, DataPackageOperation
from win32more.Windows.Storage import StorageFile, IStorageItem

ROOT = Path('D:/OldNewiOS/outputs/live-logs')
XAML = '''<Grid xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" Padding="24" RowSpacing="14">
 <Grid.RowDefinitions><RowDefinition Height="Auto"/><RowDefinition Height="Auto"/><RowDefinition Height="Auto"/><RowDefinition Height="*"/><RowDefinition Height="Auto"/></Grid.RowDefinitions>
 <StackPanel Spacing="6"><TextBlock Text="OldNewiOS 实时日志" FontSize="26" FontWeight="SemiBold"/><TextBlock Text="在 iPhone 的诊断页输入下面的电脑 IP，然后点连接。" TextWrapping="Wrap" Opacity="0.75"/></StackPanel>
 <Grid Grid.Row="1" ColumnSpacing="16"><Grid.ColumnDefinitions><ColumnDefinition Width="*"/><ColumnDefinition Width="Auto"/></Grid.ColumnDefinitions><TextBlock x:Name="ComputerIP" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" FontSize="24" IsTextSelectionEnabled="True"/><Button x:Name="CopyIP" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" Grid.Column="1" Content="复制 IP"/></Grid>
 <TextBlock x:Name="Status" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" Grid.Row="2" Text="等待手机发送日志…" TextWrapping="Wrap"/>
 <TextBox x:Name="Report" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" Grid.Row="3" IsReadOnly="True" AcceptsReturn="True" TextWrapping="NoWrap" FontFamily="Consolas" FontSize="12" MinHeight="220" ScrollViewer.VerticalScrollBarVisibility="Auto" ScrollViewer.HorizontalScrollBarVisibility="Auto"/>
 <Grid Grid.Row="4" ColumnSpacing="12"><Grid.ColumnDefinitions><ColumnDefinition Width="*"/><ColumnDefinition Width="Auto"/><ColumnDefinition Width="Auto"/></Grid.ColumnDefinitions><Border x:Name="DragFile" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" CanDrag="True" Padding="16,12" CornerRadius="8" Background="#183276CC"><TextBlock Text="拖动这里，把最新日志发到聊天" TextWrapping="Wrap"/></Border><Button x:Name="CopyReport" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" Grid.Column="1" Content="复制文本" VerticalAlignment="Center"/><Button x:Name="OpenFolder" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" Grid.Column="2" Content="打开文件夹" VerticalAlignment="Center"/></Grid>
</Grid>'''


class App(XamlApplication):
    def OnLaunched(self, args):
        self.window = Window()
        self.window.Title = 'OldNewiOS 实时日志'
        root = XamlReader.Load(XAML).as_(FrameworkElement)
        self.window.Content = root
        self.ip_text = root.FindName('ComputerIP').as_(TextBlock)
        self.status = root.FindName('Status').as_(TextBlock)
        self.report = root.FindName('Report').as_(TextBox)
        self.drag = root.FindName('DragFile').as_(Border)
        self.collector = None
        self.address = ''
        self.current = ''
        try:
            self.address = tailscale_ip()
            self.collector = Collector(ROOT, self.address)
            self.collector.start()
            self.ip_text.Text = self.address
        except Exception as error:
            self.ip_text.Text = '请先连接 Tailscale'
            self.status.Text = str(error)
        root.FindName('CopyIP').as_(Button).add_Click(lambda *_: self.copy(self.address))
        root.FindName('CopyReport').as_(Button).add_Click(lambda *_: self.copy(self.current))
        root.FindName('OpenFolder').as_(Button).add_Click(lambda *_: os.startfile(str(ROOT)))
        self.drag.add_DragStarting(self.start_drag)
        self.window.add_Closed(self.closed)
        self.timer = DispatcherTimer()
        self.timer.Interval = TimeSpan(Duration=10_000_000)
        self.timer.add_Tick(self.update)
        self.timer.Start()
        self.window.Activate()
        self.window.AppWindow.Resize(SizeInt32(Width=1200, Height=860))
        self.window.AppWindow.Show()
        if self.collector and self.collector.latest.exists():
            self.current = self.collector.latest.read_text(encoding='utf-8')
            self.report.Text = self.current
            self.status.Text = '已载入上次日志；等待手机更新…'

    def update(self, *_):
        if not self.collector: return
        latest = None
        while True:
            try: latest = self.collector.events.get_nowait()
            except queue.Empty: break
        if latest:
            self.current = latest['report']
            self.report.Text = self.current
            self.status.Text = f"已收到 · {latest['app']} · {latest['received'][11:19]} UTC"

    def copy(self, text):
        if text:
            data = DataPackage(); data.SetText(text)
            Clipboard.SetContent(data); Clipboard.Flush()

    def start_drag(self, sender, args):
        if not self.collector or not self.collector.latest.exists():
            args.Cancel = True; return
        deferred = args.GetDeferral()
        asyncui.create_task(self.prepare_drag(args, deferred))

    async def prepare_drag(self, args, deferred):
        try:
            file = await StorageFile.GetFileFromPathAsync(str(self.collector.latest))
            args.AllowedOperations = DataPackageOperation.Copy
            args.Data.RequestedOperation = DataPackageOperation.Copy
            args.Data.SetStorageItems([file.as_(IStorageItem)], True)
            args.Data.SetText(self.current)
        except Exception as error:
            args.Cancel = True
            self.status.Text = f'无法拖出文件：{error}'
        finally: deferred.Complete()

    def closed(self, *_):
        self.timer.Stop()
        if self.collector:
            threading.Thread(target=self.collector.close, daemon=True).start()


if __name__ == '__main__':
    # A second shortcut click keeps the existing receiver and listener active.
    import ctypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    receiver_mutex = kernel.CreateMutexW(None, False, 'Local\\OldNewiOS_LiveLogs_27891')
    if not receiver_mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel.CloseHandle(receiver_mutex)
        raise SystemExit(0)
    try:
        XamlApplication.Start(App)
    finally:
        kernel.CloseHandle(receiver_mutex)
