# Henge：可借鉴的虚拟 Mac 路线，不是 iPadOS 客体后端

2026-12-24 核对 Henge 上游 main，提交
`86c81d05745541f23ee6d1bc8c253d2c689aa5ba`。这是文档和源码核查，没有在本项目运行 Henge，也没有验证 iPadOS 客体。

Henge 确实报告能在 iOS/iPadOS 17 及以上的宿主设备运行 macOS 客体；README 称 macOS 可在 iPhone 17 Pro 到达锁屏。宿主最低要求是 A14/M1，[安装目录](https://github.com/Leviidev/Henge/blob/86c81d05745541f23ee6d1bc8c253d2c689aa5ba/ios/Henge/Installer.swift#L17)列出 Ventura 13.6、Sonoma 14.6.1、Sequoia 15.6.1、Tahoe 26.6.2 和 macOS 27.2（26B123）。它明确要求 JIT，且 README 说当前只在 iPhone 17 Pro 真机测试，iPad 支持尚未真机测试。

这不是“在 iPhone 上直接运行 iPadOS”。Henge 的 CPU、MMU、设备模型与恢复流程共同模拟的是虚拟 Mac：

| 方面 | Henge 上游记录 | 对 `iPad7,1 / 21H461` 的差异 |
|---|---|---|
| CPU/MMU | 自有 ARM64→ARM64 JIT、软件 MMU 与异常处理；README 明确不是 Hypervisor、QEMU 或 Virtualization.framework | 可研究其 JIT/MMU 组织，但 iPadOS 客体的完整指令、异常与内存语义仍须独立验证 |
| 虚拟硬件 | 参考 QEMU `vmapple` 的虚拟 Mac，包含 GIC、定时器、PCI/VirtIO、USB 和虚拟 GPU | 需要兼容 iPadOS 所需的设备/固件协议；`VirtualMac2,1` 不能伪装成 `j120ap` |
| 启动 | 用 Apple AVPBooter 启动虚拟 Mac；Apple macOS 14.6.1 恢复镜像中的 ROM 被用于启动较新的 macOS | iPadOS 17.7.11 目标是 iPad 固件的 iBoot/DarwinBoot、ADT、XNU、存储及安全组件，不是 AVPBooter/Mac 恢复链 |
| 个性化恢复 | 新虚拟 Mac 创建时保存一个稳定的随机 ECID；安装路径把它传给 idevicerestore，再通过虚拟 USB/DFU 执行 UniversalMac restore。Henge 文档称 Apple 签名服务器按该 ECID 个性化 Mac 启动链 | 这是可参考的结构；产品型号仍来自 Mac restore/AVPBooter。它没有证明 Apple 会给虚拟 `j120ap` 签发匹配的 iPadOS 启动授权 |
| GPU | macOS Apple PVG 命令由 Henge 的 Metal 回放器处理 | 可以研究命令流到 Metal 的结构，但不能直接认定 iPadOS GPU 驱动使用相同协议 |

README 的 iOS/iPadOS 17+ 指宿主系统；其可运行的客体是 macOS，不是 iOS 16–26。公开说明中的 Mac 用户可正常操作和安装 app 是项目自己的实测声明；README 图库里的部分预览明确是应用画面/渲染器示例，不应单独作为客体启动证据。修改 `About This Mac` 的型号字符串也不会改变驱动匹配或把虚拟 Mac 变成 iPad。

还要区分“支持虚拟 Mac 的签名流程”与“每次都能成功取得授权”：Henge 的 [公开 issue #113](https://github.com/Leviidev/Henge/issues/113) 报告 iPad Pro M4 宿主上，下载和虚拟机准备完成，但 restore 阶段发送 TSS 请求超时、没收到状态。该 issue 记录的是一次请求失败，不是 Apple 拒绝某个虚拟 ECID，也不是 `j120ap` 的测试。

结论：Henge 是“iOS App 中通过 JIT 启动完整 macOS 客体”的强参考，尤其值得研究其虚拟 ARM64 CPU/MMU、Apple PVG 到 Metal 的桥接、虚拟 USB/DFU restore 与 ECID 个性化流程。它不是可直接换入的 iPadOS 启动器。当前没有上游证据证明 Henge 启动过 `iPad7,1 / iPadOS 17.7.11 / 21H461`，也没有证据证明 Apple 会为虚拟 `j120ap` 授权。

后续若继续这个目标，应先把 Henge 作为**架构参考**，并单独验证 iPad 产品身份的 restore/personalization 是否能得到 Apple 授权、该客体能否完成 DarwinBoot/XNU/launchd、进入 SpringBoard 且响应触摸。保持现有启动门禁，直到这些证据真实存在。JIT 只解决 CPU 执行速度，不自动补齐上述启动链。

## 可以迁移成实验的实现细节

对照固定的 Henge 源码，值得先做的是**独立性能与生命周期实验**，而不是换掉设备模型：它把 ARM64 直译、软件 MMU 快路径、较冷的 MMIO/缺页路径和短翻译块串接拆开。当前项目已有 QEMU TCG JIT；在同一份自写、非 Apple 的 ARM64 ROM 上测量现有 TCG JIT，才可以判断 Henge 的组织方式是否有收益。Henge 自己说明其指令/异常和设备行为有差异，因此不能把它的解释器语义直接套到 Apple 客体。

图形方面，Henge 的 Metal 后端接收的是 macOS Apple PVG 命令；它先检测宿主管线解码能力，并给 drawable 等待设置上限，再用渲染代次阻止旧任务呈现到已切换的视图。这些边界处理可以用已有的 iOS 27 自写帧测试验证，不能据此宣称 iPadOS 的 GPU 驱动兼容 Apple PVG。输入方面，Henge 保留触点 ID/时间戳并按帧汇总，但其 iOS 入口模拟的是 USB Magic Trackpad 2，且最多五指。它可作为顺序与去重测试的参考，不满足 iPad 触屏协议，也不满足按宿主支持数量决定上限。

这次没有复制 Henge 代码；上游 `core/`、`devices/`、`host/` 和 `ios/` 标注 GPL-2.0-or-later。若以后直接移植源码，应先做许可证与构建边界审查。

来源：

- [Henge README and supported systems](https://github.com/Leviidev/Henge/blob/86c81d05745541f23ee6d1bc8c253d2c689aa5ba/README.md#L24)
- [Henge architecture: translator, virtual Mac, AVPBooter, and restore](https://github.com/Leviidev/Henge/blob/86c81d05745541f23ee6d1bc8c253d2c689aa5ba/docs/architecture.md)
- [Henge iOS host implementation and JIT requirements](https://github.com/Leviidev/Henge/blob/86c81d05745541f23ee6d1bc8c253d2c689aa5ba/ios/README.md)
- [Henge's persistent virtual-Mac ECID and restore call](https://github.com/Leviidev/Henge/blob/86c81d05745541f23ee6d1bc8c253d2c689aa5ba/ios/Henge/Installer.swift#L196)
- [Henge's standard restore/TSS and virtual USB implementation](https://github.com/Leviidev/Henge/blob/86c81d05745541f23ee6d1bc8c253d2c689aa5ba/host/install.c#L50)
- [Henge issue: TSS request timeout on an iPad host](https://github.com/Leviidev/Henge/issues/113)
- [QEMU `vmapple` device-model reference](https://github.com/Leviidev/Henge/tree/86c81d05745541f23ee6d1bc8c253d2c689aa5ba/devices)
