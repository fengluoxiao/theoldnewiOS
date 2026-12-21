# iOS 27 宿主内的作者 CPU ROM 检查

`simulator_cpu_check.py` 使用同轮独立帧检查已经构建的 Simulator 解释器，
在一个新的 iOS 27 应用进程中运行 `firmware-backend-cpu.S`。它不调用产品
构建器或固件准备器，不加载 Apple 固件、密钥、系统组件或游戏。

引擎报告和库的目标、平台及哈希必须匹配。使用实际 iOS Simulator 库，
不复用设备或 macOS 对象，也不因 CPU 测试而重建第二份解释器。

作者 ROM 的 28 项语义检查覆盖移位和旋转、整数标志位、条件执行、
不同位宽的有符号/无符号载入及写入、32 位地址运算、ARM/Thumb 切换、
寄存器重叠和 VFPv2 运算。正确输出必须完整匹配
`abcdefghijklmnopqrstuvwxyzzzE`，任意大写错误字节、缺少字节或超时均失败。

共享 ROM 原本使用 semihost `SYS_EXIT` 结束；固定 QEMU 的这个入口会
直接调用宿主进程的 `exit()`。本工具只对作者 ROM 的唯一结束尾部进行
严格匹配并生成测试专用的 `SYS_READC` 屏障，全部语义检查保持原样。
报告分别保存共享源码、派生源码和实际 ROM 的哈希及结束适配说明。
收到完整结果后，还须走真实 QEMU 退出路径、取得返回值 0 并成功
`pthread_join`，才允许最终通过。不能把进程消失视为正常完成。

公开 `xcode-27` 的帧检查任务在同一构建机上运行它，并保存独立的
`build/firmware-simulator-cpu/evidence/`。入口为：

```sh
python3 scripts/firmware/simulator_cpu_check.py \
  --engine-report build/firmware-frame-bridge/evidence/simulator-engine.json \
  --work build/firmware-simulator-cpu
```

Windows 上的解析、源码和判据检查仅是工具逻辑证据。只有实际
iOS 27 应用执行完成才能算本项通过；即使通过，也只覆盖这段作者程序，
不证明完整固件启动、SpringBoard、物理设备性能或白苹果问题已经修复。

run579 的原始宿主已完成这 28 项检查及正常退出/join，但把执行标记
装箱为 JSON 整数 `1`，使当时的 strict checker 步骤失败。原始报告保留
失败；独立复核单独记录。新宿主显式输出布尔值，校验器只对这个兼容
字段接受 `true` 或精确整数 `1`；完整结果、整数退出码零和所有
started/exited/joined 布尔字段仍严格校验，不能用普通 truthiness 通过。

只重跑此项时，内部任务同时设置 `firmware_frame_bridge_only` 和
`firmware_cpu_only`。前一步使用 `frame_bridge_check.py --build-engine-only`
准备独立引擎，帧报告明确为 `compiled-only`，所有客体/应用/帧执行标记
仍为 false；随后 CPU 步骤独立执行。这个模式不会把已通过的旧帧结果
充当本轮新结果。
