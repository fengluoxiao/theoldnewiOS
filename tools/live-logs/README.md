# OldNewiOS 实时日志

Windows 接收端使用 Python 与原生 WinUI 3。

1. 电脑和 iPhone 连接到同一个 Tailscale 网络。
2. 运行 `receiver.py`，或打开已安装目录中的「OldNewiOS 实时日志」快捷方式。
3. 在 OldNewiOS 的「诊断」页输入接收窗口显示的电脑 IP，点「连接」。固定端口为 `27891`。
4. 运行游戏。窗口每隔几秒收到更新；将底部的日志卡片拖进聊天，或点击「复制文本」。

本机安装路径为 `D:/OldNewiOS/tools/log-receiver`，日志保存在 `D:/OldNewiOS/outputs/live-logs`。接收端只绑定电脑的 Tailscale IPv4 地址。iPhone 主动发送，不需要在手机上开放监听端口。

宿主整个进程退出或被 iOS 挂起时发送会停止，电脑保留最后收到的内容。再次打开 OldNewiOS 会按已保存的 IP 恢复发送，包括上一轮落盘日志。

首次安装依赖：`python -m pip install -r requirements.txt`。

不需要窗口时可使用 `python collector.py`。`--bind 127.0.0.1 --port 0` 仅用于本机协议测试。
