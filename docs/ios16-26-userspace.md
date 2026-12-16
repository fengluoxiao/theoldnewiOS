# iOS16–26 用户空间运行可行性

核查日期：2026-12-16。宿主限定普通 iOS27 App，无 JIT、客体 AOT、越狱或额外权限。
仅阅读源码/文档，没有运行 Android、Linux、WSL 或客体系统。

**用户空间路线值得研究；iDroid 的 Android 原生执行后端不能直接移植到普通 iOS27 App。
在当前限制下，可研究“ARM64/arm64e 解释执行 + 通用内核 ABI/系统服务适配 + 原版系统用户空间”。
目前没有本项目 iOS16–26 成功证据，也没有查到 iDroid 覆盖这段版本范围的验证。**

## iDroid 实际架构

项目为 [tiann/iDroid](https://github.com/tiann/iDroid)，本次固定源码
`c554e1d05e7e70794c91dd455c6fee82175e46c1`。

- `ikernel` 映射原版 Mach-O、dyld 和 shared cache，CPU 直接运行 ARM64。
- 通过按指令地址筛选的 seccomp/SIGSYS 接管 SVC，模拟 BSD、Mach IPC、IOKit、kqueue 等。
- 客体进程是 fork 出的 Linux 进程，端口、消息、IOSurface 等状态放在共享 arena。
- 原版 launchd、系统守护进程、SpringBoard、UIKit 等运行；不是画一个仿 iOS 桌面。
- GPU 路线是 Metal 用户驱动适配和 Vulkan 转译；CPU 渲染有单独路径。

README 的“no CPU emulation”不能扩展为“没有改写代码/生成可执行内存”。
本次 `kernel/loader.cpp:433` 的 `emit_svc_trampoline` 写入 ARM64 指令，
随后在 474 行 `mprotect(PROT_READ|PROT_EXEC)`；503 行说明将大部分 SVC
改指向用户空间跳板。`fwprep/cache.go` 还改写线程指针与部分 ISA 指令。
这不是把全部客体代码做 JIT，但仍需生成/修改后执行机器码的权限。

## 移到 iOS27 的差异

| 能力 | iDroid / Android | 普通 iOS27 App 下的替代工作 |
|---|---|---|
| 加载与执行外部代码 | 映射准备后的固件可执行页、生成跳板 | 任意导入 shared cache 并不能直接执行；解释器将代码当数据读取 |
| 系统调用拦截 | seccomp、SIGSYS、SVC 跳板 | 解释器识别 SVC，调用统一 BSD/Mach ABI 实现；宿主无公开 seccomp 等价接口 |
| 多进程 | fork、共享内存、Linux 进程隔离 | App 内虚拟任务、各自地址空间、线程/TLS/端口/信号；不能把客体 launchd 直接交给宿主启动 |
| PAC / arm64e | Linux prctl 控制密钥，兼容改写 | 按客体语义解释或虚拟化认证，不能关闭宿主 PAC 或使用宿主密钥冒充客体 |
| 图形 | IOKit 用户驱动、Metal→Vulkan | 旧版 Metal/IOSurface/CA 服务 ABI→宿主 Metal；同名框架不保证旧私有 ABI 可直用 |
| 原版界面 | 客体系统进程和框架 | 保留原版 UIKit、SwiftUI/系统框架与资源，适配在其下方，不重写页面 |

只省掉模拟的硬件、iBoot 和客体 XNU 内核；系统服务、地址空间、调度、同步、
文件/权限和渲染契约仍必须正确。运行一个应用及它的系统依赖，比运行完整
launchd/SpringBoard 用户空间范围小；两者不能混称为“整个系统已经能运行”。

## 跨版本与性能

本次 README 默认目标是 iPhone14 的 iOS27.2.1，不是 iOS16–26 通用认证。
`fwprep/cache.go:665` 按 shared cache UUID 选择补丁，并明确其他 cache 的
默认补丁可能因目标不匹配而失败。这是需要重新设计的版本耦合，不能照搬为
本项目的“按地址/版本跳过执行”。

跨版本应集中实现 Mach 消息/MIG、系统调用族、dyld3/4、chained fixups、
shared cache/subcache、Objective-C/Swift ABI、ARM64/arm64e 指令语义和设备服务协议；
协议差异按版本/能力协商，不能承诺一个固件通过就覆盖所有版本。

Android 原生 CPU 执行的启动时间/FPS不适用于本方案。用户空间解释通常能少解释
一层内核及驱动，但实际瓶颈还包括系统进程数、内存、同步、宿主调用频率与 GPU。
性能必须由 iOS27 原生/真机实测，当前没有数据。

## 来源

- [README](https://github.com/tiann/iDroid/blob/c554e1d05e7e70794c91dd455c6fee82175e46c1/README.md)
- [架构](https://github.com/tiann/iDroid/blob/c554e1d05e7e70794c91dd455c6fee82175e46c1/docs/architecture.md)
- [加载器与 SVC 跳板](https://github.com/tiann/iDroid/blob/c554e1d05e7e70794c91dd455c6fee82175e46c1/kernel/loader.cpp#L433)
- [固件准备/缓存补丁](https://github.com/tiann/iDroid/blob/c554e1d05e7e70794c91dd455c6fee82175e46c1/tools/fwprep/cache.go#L665)
- [已知问题](https://github.com/tiann/iDroid/blob/c554e1d05e7e70794c91dd455c6fee82175e46c1/KNOWN-ISSUES.md)
