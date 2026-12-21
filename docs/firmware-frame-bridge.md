# iOS 27 内的完整 LCD 帧路径检查

此内部检查为了解决已有证据的边界：原生 macOS 手写 ROM 检查覆盖了 CPU、
MMIO 和 LCD，单独的 iOS 27 EAGL 检查覆盖了宿主图形适配器；两者都没有
执行 iOS 应用中的 QEMU 帧环、复制、CGImage 与实际屏幕呈现的完整路径。

`frame_bridge_check.py` 独立构建一个 iOS 27 Simulator 测试宿主和解释器。
默认使用产品当前的 TCTI 和 `tcg,thread=multi` 调度模式，客体仍为单核；
`--backend tci` 只作为明确标注的基线，不能
用它的结果宣称 TCTI 在 iOS 宿主内也已通过。
它只执行已有的手写 `firmware-backend-display.S`，不载入 Apple 固件、
系统组件、游戏 IPA 或准备器，不需要任何固件密钥，不改变签名、激活
或安全启动检查。所有依赖均为独立的 Simulator 目标构建，不复用 macOS
或 iPhoneOS 静态库。它也不构建或交付产品 IPA。

链接会保留生产共用桥实际引用的多种设备实现；按键、关机和传感器入口
含有跨机型引用，不能仅凭本次运行机型删掉这些真实对象。报告分别记录
编译模型闭包与实际实例化的 `iPod-Touch`。其他机型的代码被链接不等于
它们已经运行或通过测试。

三个阶段分别是绿色初始帧、同一显存页改成蓝色、换显存页后的红色。
客体每次等待真实虚拟 vblank 后停在 semihost 读取屏障，宿主只有在以下
检查全部成立后才允许客体进入下一阶段：

1. 使用生产帧复制函数拿到 320×480 的完整帧，153,600 个像素全部匹配。
2. 使用生产 BGRX 描述和帧池把真实像素提交给 CGImage/CALayer。
3. 等待两个显示回调，再由外部 `simctl io screenshot` 取得实际屏幕截图。
4. 原生 CoreGraphics 解码截图，在屏幕中央矩形内逐像素核对颜色。
   检查范围为屏幕宽度的 40%、高度的 20%，RGB 允许最多 6 的色彩转换误差，
   每个被测像素都必须通过；完整客体帧的检查仍要求全部精确匹配。
5. 外部驱动原子写入对应 ACK，宿主才把它传回客体。

最终还要求收到客体 `E` 结束标记、三帧发布序列递增，以及真实 QEMU
引擎正常退出。创建模拟器、生命周期标记、引擎心跳或任意一个阶段通过，
均不能替代完整结果。失败时只清理此次创建的模拟器，保留首个失败阶段。

在 `ios.yml` 的已有 workflow dispatch 中选择 `firmware_frame_bridge_only`，
会独立运行 `xcode-27` job，其余构建和回归任务明确跳过。原生执行入口为：

```sh
python3 scripts/firmware/frame_bridge_check.py --work build/firmware-frame-bridge
```

证据保存在该目录的 `evidence/`，包括固定源码、编译和链接元数据、
客体 ROM hash、各阶段原始状态、真实 PNG 截图、截图像素判定和最终结果。

通过只证明这一条手写 LCD 程序在 iOS 27 Simulator 的端到端帧路径。
它不证明 Apple 固件进入桌面，不覆盖客体 GLES 服务或 SpringBoard，
不证明物理设备 GPU 性能，也不代替用户真机上的启动和稳定性验证。
