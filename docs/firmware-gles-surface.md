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

打包前置检查会模拟编译器和签名器，实际执行各夹具的复制、plist 和
哈希回执逻辑，并故意放入旧的另一种 ROM，保证回执只对应本次选中的
资源。这能检查资源闭包，不能证明原生编译、签名或应用启动。

该范围只验证 direct CP15 wire 和 legacy context 0。它不证明新的
context handle、真实应用 shim、CAEAGLLayer/CoreAnimation 生命周期、
完整旧系统启动或白苹果问题已经修复，也不生成产品 IPA。
legacy context 0 本身不进入 `gles_contexts` 表，也不进入特殊异步
present 准备通道；即使默认 GL worker 配置保留，也不能据此宣称
native-context 的异步 present 队列已经通过。

`gles-mmu` 是另一个独立夹具，保留 `gles-surface` 基线。它用于检查
ARMv6 MMU 开启后，User 模式请求结构、完整 spill 和目标显存使用不同
于物理 RAM 的虚拟地址时，生产服务是否仍能读取参数并写回真实帧。
驱动要求完整 `MPH` 前缀，不能用原来的 `PH` 通过；其中 M 必须由
客体实际检查 MMU 控制状态、页表选择、User 栈和地址别名后发出。

该选择同样要求七个实际颜色帧、截图和槽位回收，且不生成产品 IPA。
夹具标签、源码检查或测试入口接通均不代表 MMU 路径已经执行通过；
需另有同提交的 iOS27 原生运行产物。它仍不覆盖原生 context handle、
特殊异步 present 或完整系统启动。

MMU 夹具的 L1 位于物理 `0x08004000`，两张 coarse L2 位于
`0x08002000` / `0x08003000`；保留代码、SVC 栈/RAM 和 LCD 的
identity 映射。User 请求、spill、显存虚拟地址分别为 `0x00400000`、
`0x00401000`、`0x00402000`，指向物理 `0x0800e000`、`0x0800c000`、
`0x08010000`。150 页显存恰好止于用户栈页之前；栈顶为 `0x00499000`。
User 还通过 `0x00500000` 别名写入请求页，并核对另两个别名，才发 M。
页表使用 XP、domain0 client、AP3/XN0 与 Strongly-ordered 属性；这不
检查权限拒绝、禁止执行或普通 cacheable 内存行为。

所选 ROM 在构建独立引擎前先由 Xcode clang 只做汇编与布局断言检查；
此预检不链接、不执行。Windows Zig 的汇编和 ELF relocation 检查也
只是局部证据，不能替代真实 Xcode/iOS27 运行。

`gles-mmu-fault` 使用同一源文件的可选扩展，wrapper 仅定义
`ONIOS_MMU_FAULTS` 后 include 基线；回执同时记录 wrapper 和实际实现
的源码哈希。关闭扩展后的本地 `.text` 和 relocation 与 run583 基线
一致，不能把这个局部检查当成新增原生运行。

此扩展按顺序验证 ARM/User 缺页读取、Thumb/User 缺页读取、ARM/User
只读页写入。Abort handler 使用预先初始化的独立 banked stack，核对
三次故障的精确 `LR_abt-8`、`SPSR.T/mode`、`DFAR` 与 `DFSR` 状态，
再更新 PTE、完成屏障并清 TLB，以 `subs pc,lr,#8` 恢复状态并重试。
User 侧必须读到真实数据、写入真实目标并观察准确异常计数1/2/3，才
分别输出 F/T/W；驱动要求完整 `MFTWPH`，`MPH` 无法替代。

全部故障及修复都是作者程序自身的普通内存操作，不涉及固件、系统
保护或 PC 跳过。它补的是异常恢复覆盖，不表示已经找到生产错误。

每个已经提交到宿主图层的阶段还会保存一份带阶段名的应用内图层 PNG。
外部 `simctl screenshot` 超时后，检查器先确认有没有刚写出的外部 PNG；
没有时才使用这份同一 `guestView.layer` 的内部快照进行独立像素校验，
并在报告中标记 `internal-layer-fallback`。这能保留客体到 iOS 图层的
证据，但不会冒称为 Simulator 外部屏幕截图。旧的 `simctl` 和 PNG
超时记录仍会保留，便于区分宿主传输故障与客体执行结果。
