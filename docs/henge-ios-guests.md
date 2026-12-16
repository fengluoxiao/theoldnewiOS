# Henge 与 iOS 16–26 客体

2026-12-16核对Leviidev/Henge，源码提交
`86c81d05745541f23ee6d1bc8c253d2c689aa5ba`。仅文档/源码核查，未运行现代iOS客体。

Henge目前不能直接作为本项目“无JIT运行iOS16–26”的后端。其README明确
要求JIT；architecture描述ARM64到ARM64动态翻译，常规指令复制进新代码块，
访存、分支、系统寄存器和异常改写。它不是硬件虚拟化，普通iOS App没有
Hypervisor权限并不妨碍这个JIT方案，但JIT权限仍与本项目的限制冲突。

| 方面 | 已核对的现状 | iOS客体还需要的工作 |
|---|---|---|
| CPU/MMU | 自有ARM64翻译器、软件MMU、异常；PAC指令按其虚拟机规则处理 | 新增且验证无JIT解释后端，并检查目标iOS所需指令、异常及内存保护语义 |
| 设备 | 参考QEMU `vmapple` 的虚拟Mac，GIC、VirtIO、虚拟PCI等 | 为具体iPhone/SoC实现相应设备或建立经过验证的虚拟iOS启动平台 |
| 启动 | AVPBooter、VirtualMac2,1身份、macOS IPSW及Mac恢复流程 | 匹配iOS固件的iBoot/内核/设备树/存储/安全服务和恢复链路 |
| GPU | macOS的Apple PVG命令由Metal回放 | 证明目标iOS能使用该协议，或实现其图形驱动接口；不能直接推定可共用 |
| 资源 | 作者提供macOS的4/6/8GB客体内存选项 | 重新测普通iPhone进程可用内存、系统整体解释性能、温升和启动时间 |

README的“iOS/iPadOS17+”和外接显示器“iOS17–27”指宿主。它列出的
可运行系统是macOS Ventura/Sonoma/Sequoia/Tahoe等，并非iOS16–26。
修改`About This Mac`的model字符串也不会改变驱动匹配或把虚拟Mac变成iPhone。

结论：ARM64 CPU/MMU、Metal命令回放、恢复传输的设计有借鉴价值；直接导入
iOS16–26 IPSW就能运行没有证据。若保持无JIT，需要新的解释执行与手机平台
适配工程，不能作为当前iPhoneOS3–iOS9方案的现成替代，也不承诺性能。

来源：

- [Henge README](https://github.com/Leviidev/Henge/blob/86c81d05745541f23ee6d1bc8c253d2c689aa5ba/README.md)
- [Henge architecture](https://github.com/Leviidev/Henge/blob/86c81d05745541f23ee6d1bc8c253d2c689aa5ba/docs/architecture.md)
- [Henge设备模型](https://github.com/Leviidev/Henge/tree/86c81d05745541f23ee6d1bc8c253d2c689aa5ba/devices)
