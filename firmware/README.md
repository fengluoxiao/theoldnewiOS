# 固件模式（实验阶段）

宿主仅 iOS27，CPU 使用 QEMU TCI 解释执行，无 JIT、客体 AOT 或额外签名权限。
系统界面由客体固件提供。独立 bundle ID，保留原 OldNewiOS 的资源和存档。

8d920fc 真机反馈：导入成功，点击启动后退出。用户 runtime.log 明确指出
`AMC decoding requires a build with libavcodec support`，引擎初始化主动退出，
还未进入固件执行。本批补 FFmpeg 的 AAC/MP3/ALAC/H264 解码与 AAC 编码；
编译前后核对 codec 组件与 IT_HAVE_AVCODEC，启动前检查真实 codec 注册。
TCI 缓存上限设为 64MiB。初始化退出仅在同线程、初始化阶段返回宿主，
引擎不能在同一进程重启；不尝试恢复任意信号或运行时内存错误。

5bf3cb0 真机日志已确认 codec mask=31，上述媒体检查通过；接着因
`unknown type 'unimplemented-device'` 在机器初始化退出，尚未启动客体。
当前构建补入上游 UNIMP、SPLIT_IRQ、OR_IRQ 共享设备，按同一清单检查
Kconfig 与实际 Ninja 链接输入，正常 QOM 注册后、创建机器前批量检查
五个共享设备类型。UNIMP 是上游已有的未建模 MMIO 占位设备，不代表
相关硬件功能已经实现，也不跳过客体指令。

启动前及引擎日志直接写入应用容器 `Documents/Firmware-host.log`；上轮日志保留为
`Documents/Firmware-host-previous.log`，旧包每个固件目录的 runtime.log 也继续保留，
用户可在 LiveContainer 查看。初始化失败后需要完全重新启动宿主进程，不能在同一
进程重试 QEMU；不会删除固件或存档。

当前只接入 iPod touch 2G 的已准备固件目录。**尚无本项目 iOS27 固件启动成功记录，
不能视为已经支持 iOS3–9。** 首个验收目标为 iOS3.1.3；N88、N42 及 iOS6–9 后续接入。
本阶段尚未接音频、网络、传感器、快照与 IPSW 准备；触摸暂用上游两触点接口。
支持导入带 bootrom.bin 的 LightTouch format-2 稀疏目录（n72ap/直接 iBoot）；
逐组件/解压块验证 SHA256，在宿主后台恢复稀疏 NAND，不把 8GB 逻辑镜像读入内存。

导入文件夹需包含 `firmware.json`、匹配的 bootrom/NOR 和可写 NAND 存储。
导入会复制目录，不覆盖已有实例。固件不得加入公开仓库或公开 Actions artifact。
每次应用进程只能启动一次 QEMU；停止后重新打开应用。切后台在 willResignActive 暂停图形。

示例清单（路径必须相对，不能包含符号链接或逗号）：

```json
{
  "format": 1,
  "name": "iPod touch 2G — iOS 3.1.3",
  "machine": "iPod-Touch",
  "osVersion": "3.1.3",
  "files": {
    "bootrom": "bootrom.bin",
    "nor": "nor.bin",
    "nand": "nand"
  }
}
```

NAND 的 cs0–cs3 目录或 cs0.pages–cs3.pages 稀疏镜像必须来自同一次固件准备，
不能把 IPSW 解压后更名当作 NAND。直接 iBoot 模式另在 files 指定 iboot、gidBlobs，
aesUID/ecid 从同次准备的 device.lock.json 获取，不盲用另一台设备的参数。
日志在导入实例的 `runtime.log`，通过现有共享文件路径读取。

后续 d214285 真机确认共享设备检查 missing=0，iBoot 已识别 NAND/FTL 并加载内核缓存，
但用户一直看到苹果 Logo，尚无系统完整启动证据。当前加入每五秒的宿主独立心跳、
QEMU 主循环和 vCPU 安全工作点采样，以及定时器触发/确认/启动计数；不修改客体寄存器、
指令或时钟速率，不把某次 PC 重复等同于卡死。静止画面不再为每次刷新分配像素缓冲。

ec90a2e 真机新日志已确认约十秒进入 usr32，虚拟时钟和定时器持续推进，
但约十秒后呈现序号一直是4，七十秒时仍显示苹果 Logo。不能再归因为内核未执行。
对照固定上游模型和 LightTouch 的 BootRecipe.iPod，当前宿主遗漏了其必需环境
`IT_TVOUT_READY=1`。本批在 QEMU 初始化前补齐并记录到日志/构建清单，适用于这套
共享设备模型，不按固件版本或客体地址跳过代码。该开关让上游 TV-Out 就绪握手返回
兼容状态，其中部分未知寄存器仍返回全1；这是上游兼容选项，**不是完整硬件建模**，
仍需完善具体寄存器与状态转换。新包尚待真机确认是否解除 Logo 等待。

“运行日志”在系统运行时也可打开，自动刷新日志末尾；“导出”提供当前完整日志、
上次日志与运行标记的文件副本，通过系统分享面板保存或分享。原文件继续留在 Documents。
运行标记在引擎返回时删除，在运行期间存在是正常的，不能单凭它判定闪退。

主页采用与 OldNewiOS 库相近的蓝靛渐变、材质卡片和设备列表。新增苹果 CDN HTTPS
IPSW 下载、进度/取消、本地 IPSW 导入、SHA256 校验与 ZIP/ZIP64 流式解压。
内置八项 iPhoneOS3 至 iOS9 目录，元数据来自 ipsw.me，实际固件只从 Apple CDN 下载；
目录提供的 SHA256/大小须匹配，用户自定义链接只记录计算结果，没有预置可信摘要。
解压检查路径、重复名称、符号链接、文件大小上限和 CRC；取消或失败会清除新建的
解压暂存目录，并保留已下载 IPSW。合成 ZIP 的 Xcode 宿主文件测试只是局部逻辑证据。
原始恢复 IPSW **不等于可启动设备**：仍缺匹配的 NAND、引导和保护数据准备。
解压资源保存在 `Documents/FirmwareDownloads`，UI 标为“待设备准备”，不会冒充可启动。

构建：主账号公开仓库 `ios.yml` 的 `firmware_only=true`，所有 job 为 `xcode-27`。
`scripts/firmware/build.py` 校验源码摘要、Xcode/SDK27、CONFIG_TCG_INTERPRETER，
从 Ninja 真实链接闭包生成嵌入库。编译证据与客体启动结果分开记录。

引擎源代码：samhenrigold/qemu-ios，固定版本见 sources.json。使用 GPL 条款，
源代码与本仓库构建胶水一并提供；不包含 Apple 固件、SDK 或客体程序。
