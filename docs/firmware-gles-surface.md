# 作者 GLES surface 通道检查

此项连接此前两类独立证据之间的空白：LCD 作者 ROM 已验证帧复制与真实
截图，EAGL self-test 已验证宿主图形适配器；两者都没有直接执行客体的
图形服务请求。本项只使用作者 ARM 程序和公开 QEMU guest-services 协议，
不载入 Apple 固件、原版组件、游戏、密钥、准备器或注入工具。
作者程序从 User 模式发送服务请求，因此只有此测试的 semihosting
显式设置 `userspace=on`，用于自写程序的字符与截图 ACK 通道；生产
默认值不变。

固定 QEMU 的请求入口是 PL0 CP15 trap，不能称为 MMIO。真实的 packed
`qemu_call_t` 长 52 字节；调用号在偏移 0，slot/context/argc/spill/inline
args 在偏移 4/8/12/16/20，64 位 retval/error 在偏移 36/44。五参数调用
的 spill 指向全部五个 uint32 参数，而不是只指向第五个。原生 C 静态
断言必须引用固定源码的真实声明，不能用另写一份结构定义作为 ABI 证据。

作者程序先验证 PING，再按 protocol 1 和固定 names-table version 完成
HELLO。每个请求都核对完整返回值和错误字段；宿主还要核对版本记录。
不能只凭 HELLO 返回非零证明版本匹配，因为固定实现会记录版本不匹配
而不一定拒绝它。测试保留生产协议行为。

绘制使用 legacy context 0 的 ClearColor、Clear 和 PRESENT_SURFACE，
以 BGRA32 格式写入 LCD scanout 使用的客体显存。七个颜色阶段保持与
LCD 夹具相同的 A–G/Z 像素、截图、provider 回收和退出要求；P/H 协议
前缀独立记录。成功像素必须来自实际图形请求的 surface 写回。

宿主在 scene active 后显式开放生产 foreground 图形入口，清理继承
测试环境。呈现路径按实际日志记录为 IOSurface 或 readback；readback
同样可能来自 EAGL 渲染。context 初始化日志不能代替逐次呈现路径证据。
模拟器的软件 renderer 也不能当作物理设备 GPU 性能证明。

内部宿主使用 `LT_GLES_PRESENT_PROF=1` 观察真正的
`[gles-present] path=mapped|readback` 记录。这个开关保留默认队列配置；
它只在首 present 后累计五秒的后续 present 才输出，因此驱动在首帧
真实截图已经验证后持 ACK 5.2 秒，再让下一次 present 产生记录。
受控等待单独记录，不作为性能数据，也不替代首次像素校验。

`IT_GLES_FRAME_METRICS` 虽然有首帧写回日志，却会关闭特殊异步 present
准备路径，因此不用于本项普通配置的证明。context 初始化或独立
self-test 的日志也不能代替实际 surface 呈现记录。

内部 workflow 选择 `firmware_frame_bridge_only=true` 和
`firmware_frame_probe=gles-surface`；它独立执行此项，跳过已有 CPU 重跑。
所有任务仍使用公开仓库的 `xcode-27`。选择该夹具不等于本项已经通过，
应以本轮实际报告和截图为准。

打包前置检查会模拟编译器和签名器，实际执行两种夹具的复制、plist 和
哈希回执逻辑，并故意放入旧的另一种 ROM，保证回执只对应本次选中的
资源。这能检查资源闭包，不能证明原生编译、签名或应用启动。

该范围只验证 direct CP15 wire 和 legacy context 0。它不证明新的
context handle、真实应用 shim、CAEAGLLayer/CoreAnimation 生命周期、
完整旧系统启动或白苹果问题已经修复，也不生成产品 IPA。
legacy context 0 本身不进入 `gles_contexts` 表，也不进入特殊异步
present 准备通道；即使默认 GL worker 配置保留，也不能据此宣称
native-context 的异步 present 队列已经通过。
