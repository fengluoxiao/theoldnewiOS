# 固件模式（实验阶段）

运行范围分为两条独立后端。iPhoneOS 3–7 的 ARM32 兼容路径继续使用 QEMU TCTI
threaded interpreter，不启用宿主 JIT，也不生成客体 AOT。format-2 AArch64 全系统
路径使用 QEMU 原生 host-side TCG JIT（最低宿主 iOS 16，Xcode 27 SDK）；JIT 由带
get-task-allow 的宿主进程经 StikDebug universal.js 授权。它仍然解释执行客体
AArch64 指令，不做客体 AOT。动态代码签名 entitlement 不加入普通构建。

format-2 只有在 tcg_region_init() 完成真实 JIT region 分配后才能把 host bridge
标为 ready；iOS 26 及以上还要求 QEMU 真实执行并返回 brk #0xf00d 的 region prepare
和 detach。StikDebug URL 被 iOS 接受或仅观察到 CS_DEBUGGED 都不算 JIT ready。
未附加、脚本未处理断点、回调缺失或等待超时都必须阻止客体进入首条指令。
此项源码集成不证明固件已经引导至 launchd/SpringBoard。

系统界面由客体固件提供。独立 bundle ID，保留原 OldNewiOS 的资源和存档。

04b5e89用户真机已确认可以进入系统，但界面很卡。Firmware-host(4).log确认同提交、
3个GL上下文、agent alive、GL协议匹配；ES1/ES2原生共享/状态/像素/着色器自检均通过，
实际GPU为Apple A20 Pro GPU / OpenGL Metal。活跃时进程约占一个核心，原生呈现仍为readback。
不能把此前无GL/Logo等待记录当作这次性能结论；呈现序号变化率也不等于连续动画帧率。

本批将原生EAGL的IOSurface目标接入共用ES1/ES2后端，逐上下文持有，resize失败保留旧目标；
设备先实际验证BGRA、行距、原点和resize像素，通过的API才启用映射路径。失败保留同步读回，
读回本身已等待GPU，因此删除其前面重复的glFinish。客体仍获得真实完整像素，不跳过绘制或客体代码。
CPU、原生GL、事件循环及UIKit分别运行，使用Darwin QoS，不绑核；客体N72仍是单核，
不能把-smp数字当作旧单核内核获得并行性能。主机改为3个不可变像素租约，CoreGraphics释放后才可复用，
避免每帧清零/分配，并禁用contents隐式动画。日志区分GL调用、present与宿主copy/image耗时。
这些是待真机比较的通用优化，不承诺60FPS；更高版本固件和ARM64用户空间仍有独立兼容范围。

1bd8b01真机新日志已经确认TCI断言消失、约10秒进入用户态；运行到200秒仍无GL上下文、
无gles-hello且agent absent，呈现序号停在4。因此尚无客体UI/原生GLES自检执行通过。
该次iBoot明确打印`gBootArgs.commandLine = [ ]`：宿主遗漏了BootRecipe的boot-args属性，
准备好的客体库/启动助手需要的参数与串口日志配置没有传给内核。
现在从保留的device.lock.json的guest_package hooks/jobs声明选择上游准备参数，
显式firmware.json.bootArguments或准备清单machine.boot-args优先；不会按固件版本或地址跳执行。
默认串口参数serial=3 debug=0x8，声明兼容助手的准备包另带其必需的AMFI/代码签名参数，
仅作用于客体内核，不改变宿主权限。字符串遵守上游255字节/%展开上限，并按QEMU规则转义逗号。
同时传递准备清单的Wi-Fi/蓝牙地址，保留设备身份。nor-rw使用实例内.firmware-runtime/nor.bin，
第一次复制原NOR，此后复用且不重置；原NOR和现有NAND继续保留。
现有导入目录不改写清单、不重新准备或清空存档。构建用合成Foundation文件/参数契约检查这条路径；
这些检查不等于iOS应用/客体启动通过，解除Logo等待仍待新真机证据。

最新两份真机日志在初始化完成后立即因`tb_gen_code: max_insns > 1`退出，
尚未执行图形自检。日志缺提交号，不能仅凭文件名确定来源；新包启动时额外记录包内提交号。
查实固定引擎默认使用960KiB的AArch64元数据分离布局，而TCI的exit_tb/goto_tb
只有signed20-bit字节偏移（约±512KiB），连单指令块也会发生越界。
本批按CONFIG_TCG_INTERPRETER恢复相邻元数据分配，保留原断言/溢出检查、所有客体指令和新GLES后端。
构建在Xcode宿主提取实际固定版本分配器与TCI编码器，先重现原布局越界，再以ASAN/UBSAN检查
修正布局和正负范围边界；这是离线局部逻辑检查，不运行客体，也不等于真机启动通过。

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

当前已在源码中按板号建立三条目标路由：n72ap → iPod touch 2G / `iPod-Touch` / N72，
n88ap → iPhone 3GS / `n88` / K48，n42ap → iPhone 5,2 / `iPhone-5` / N42。
Apple BuildManifest 确认 iPhone5,1 属于 n41ap、iPhone5,2 属于 n42ap，因此目录不再把
iPhone5,1 的 iOS 7/8/9 IPSW 错配到 n42。当前目录含 3 个同一 n42ap 目标样本：iOS 7.1.2、
8.4.1 与 9.3.5；BuildManifest/Restore 清单仍按各自版本选择组件，不按某个版本号跳过流程。
QEMU 源码已含这三个机器入口，
本批源码也为 KBoot 设备增加独立清单校验和参数路由。

这只是已准备镜像的运行入口，不是原始 IPSW 准备器。下载/解压仍不会生成 KBoot、NAND、
系统卷或恢复阶段所需材料；n88/n42 的新路由尚未经过 Xcode 27 构建或真机启动。当前
已交付 IPA 仍只接收 n72ap，不能把这份源码检查当成 iOS 3–9 全部可启动。用户已确认
04b5e89 在 iOS27 真机显示系统但运行很卡；该结果也不能替代 n88/n42 启动验证。
本阶段尚未接音频、网络、传感器、快照与 IPSW 准备；触摸暂用上游两触点接口。
LightTouch format-2 `index.json` 稀疏归档导入仍只支持带 bootrom.bin 的 n72ap/直接 iBoot。
本批源代码另外加入 n88ap 与 n42ap 的 KBoot `firmware.json` 运行描述校验/参数路由；
它不生成这些文件，也没有新的 Xcode/真机启动验证。

直接导入的 n72 文件夹需包含 `firmware.json`、匹配的 bootrom/NOR 与 NAND；n88 需 KBoot、NOR、
带 geometry 的 NAND；n42 需 KBoot 与带 geometry 的 PPN NAND。导入会复制目录，不覆盖已有实例。
固件不得加入公开仓库或公开 Actions artifact。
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
仍需完善具体寄存器与状态转换。用户确认630d6e7仍停在苹果Logo，未解决。

当前图形迁移参考 [Chestnut（原LightTouch Android）](https://github.com/blake-lucas/Chestnut)，
引擎固定到 [blake-lucas/qemu-ios](https://github.com/blake-lucas/qemu-ios/tree/caccc2bd009c066718695ef20ac83e3541c45fcb)。
复用其原生ES1/ES2共用执行器：纹理命名空间、像素打包、FBO、错误状态、队列和原生ESSL路径；
只把EGL生命周期和函数查询换为EAGL，不链接Android驱动或EGL库。上下文不再共用一个ES1对象。
呈现使用共用的有界路径，当前新增经设备像素自检准入的IOSurface映射及读回后备；像素仍需复制到客体。
没有端到端零拷贝性能承诺。共享fence通过真实APPLE_sync，
未支持时使用真实glFinish。首次客体图形调用前，在同一图形线程运行隔离的ES1/ES2自检，
检查资源共享/隔离、上下文状态、FBO像素及ES2着色器/VBO绘制；结果写入运行日志。
编译不代表这些检查已在设备运行，也不证明客体SpringBoard已经启动。
另每五秒记录真实GL上下文数、guest-package/GL协议握手及agent存活状态，不发送客体命令。

iOS7仍使用OpenGL ES：老设备ES2，A7支持ES3；旧ES1应用仍可运行。Metal从iOS8引入。
本批ES执行器只支持API1/2，**没有ES3客体执行器或A7/ARM64客体支持**，不能因此宣称iOS7固件已可用。
Chestnut的Android性能来自TCG动态翻译；本项目继续强制TCI，不能照搬其JIT性能结论。

7ec0090 已交付逐上下文 IOSurface 映射、不可变像素租约池和线程 QoS。用户反馈
仍很卡，未提供新的运行日志；旧 04b5e89 日志不代表该包的呈现路径或性能。
当前 CPU 批次提供静态编译的逐指令跳转调度，同时保留原 switch 解释器。生成时
逐字核对固定引擎的全部 79 个操作体，只替换外层调度；MMU、helper/libffi、内存
屏障、异常和退出语义不变。不生成可执行内存，不做客体 AOT 或地址特化。
首次执行前在手机上用小段合成 TCI 数据比较两个解释器的独立校验和与运行时间，
只有新调度快至少 5% 才选择它，否则保留 switch。日志标记为
`[FIRMWARE-TCI-DISPATCH]`；这不是系统帧率或应用性能通过证据。
Xcode 主机上的 ASAN/UBSAN 指令/ABI 差分检查只算局部逻辑证据，不启动客体系统。
客体硬件仍为一颗 vCPU；宿主 CPU、GL、事件循环和 UIKit 线程可以分开调度，
不能通过增大 `-smp` 假装已支持多核客体。更高版本性能仍需实际验证。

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
解压资源保存在 `Documents/FirmwareDownloads`。下载页的“继续：设备准备”与已解压资源行会打开清单检查页，
读取 `BuildManifest.plist` / `Restore.plist` 中的版本、产品类型、板号、恢复身份数和 NAND epoch；随后可导入已有的
LightTouch format-2 设备目录。现代 UniXNU 目录项现按苹果 CDN IPSW 的 HTTP Range 读取
ZIP64 中央目录与 BuildManifest，下载 Customer Erase identity 的运行组件，并补充清单提供的
iBoot/LLB/iBSS/iBEC/SEP、App Cryptex 和系统卷认证元数据。成员仍保持 Apple 下载的原始字节；下载记录标明
哪些组件需要设备个性化和 Image4。组件 Range
使用两路 32 MiB 分块、ETag/Content-Range 校验、每块 SHA256 续传、ZIP CRC 校验。
17.7.11 普通 DMG 成员留在下载后的文件形态；26.5.2/27.0.1 的 OS/
Cryptex1,SystemOS 识别为 AEA1，receipt 明确写 `requiresAEAKeyService`；仍须合法
WKMS/AEA 解密才可给 QEMU 用。独立 xcode-27 Range 合约 workflow 用合成 fixture
检查 Customer Erase identity、stored/deflate/CRC、Range 续传、损坏成员重取和复验。
它不连接 Apple key endpoint、不处理真实 IPSW 密钥，也不阻塞 IPA 主构建。
通过应用“导入 IPSW”导入完整现代固件时，会先按同一 ZIP/BuildManifest/CRC 规则
暂存可识别设备的原始组件，不再要求用户另找五个文件，也不会再次下载同一 IPSW；
旧版 iPhoneOS/iOS 继续走现有解压与 preparer 路径。任务中断后，本地完整 IPSW
优先恢复；已经写好的组件收据会先从 BuildManifest 重新推导完整的 Customer Erase 组件集合，再核对
组件路径、Personalize/Image4 标志、Apple 清单 digest、ZIP CRC、AEA1 metadata sidecar 和提取目录中的清单副本，
全部通过后才恢复任务状态。两种内容摘要在一次组件读取中同时计算；检查损坏只用于暂存完整性，不构成 Apple 签名验证。
下载组件后写入的 `modern-components.json` 会绑定清单 SHA256、组件名/大小/CRC 结果、
设备个性化要求和 `appleBootAuthorizationVerified=false`；下载不会修改 Apple 文件，收据也不授权启动。
目前手机端仍未能取得/验证目标的 Apple 启动授权，尚未生成匹配的 DarwinBoot/UEFI ESP、
ADT/root policy/trust bundle 和 format-2 `firmware.json`，也没有 iOS 17/27 到 SpringBoard 的应用启动证据。
因此 UI 可以继续校验并补齐官方组件，但不能把这一步显示为已生成可启动设备。

下面的改动是待 `xcode-27` 构建与 iOS 27 真机验证的源码批次；它们尚未出现在 539a0fa IPA 中。

2026-12-17 的 `Firmware-host(5).log` 确认来源是 `539a0fa`：运行页现在实际
显示空导航标题、外框与新图标，关机后也等到客体确认并正常返回（状态 0）。
宿主检查标记为 `title-length=0`、`screen-in-skin=1`、3 个右按钮。这解决了
旧截图是否来自新构建的问题，不再沿用旧截图判断 539a0fa。

同一日志里 IPA 错误发生在客体安装之前，宿主只报“无法读取 IPA”，没有区分
本地打开失败与 ZIP 中央目录失败。本批源码新增原文件名、大小、前 16 字节及 miniz
错误记录；对缺少资源 `CodeResources` 且 CodeDirectory 声明了资源散列的安装副本，
拟按包自带 `ResourceRules.plist` 或 iOS3 默认规则重建资源散列表，只处理宿主私有副本，
保留原 IPA、指令、requirements 和 XML/DER entitlement，并恢复可执行位。另将
MobileInstallation 回调与近期 installd ASL 错误加入 guest helper 诊断路径。
新增的本地哈希/权限/归档测试尚未由 Xcode 执行；签名是否能被客体安装器接受仍待真机验证。

静态核对 Twitter 3.2.1：ZIP CRC 完好、最低 iOS3.1、ARMv6、cryptid=0，812 个
SHA-1 代码页与原签名一致；但 CodeDirectory 有非零资源散列槽，IPA 未附
`_CodeSignature/CodeResources`。这是已发现的安装输入缺口，尚未通过客体诊断证实
它是唯一拒绝原因。新私有副本重建增加资源清单，不覆盖原始 IPA。

关机复用同一 QEMU 进程：本批尝试用 `-no-shutdown` 保留设备模型，收到客体 PMU 关机确认后
停掉显示链接并显示原设备卡片；再次启动请求冷复位并恢复运行。新增的离线顺序测试尚未运行，
也没有在 iOS 27 宿主验证重复上电或存档完整性，不能视为关机重启已修好。

本批还新增了下载完成后的设备准备检查页与可导入现成 format-2 目录的入口；它只读清单，
不生成 NAND，也没有完成原始 IPSW 准备器。UI 与清单读取测试同样待 Xcode 构建及真机验证。

下载/处理任务由应用级管理器持有，页面只订阅状态，返回、重入或切换页面不会取消。
下载使用固定标识的后台 NSURLSession，并在进程重建时接回已有下载。校验和解压
分别显示百分比及已处理/总字节数，解压开始与完成都有明确进度事件。本地导入采用
有进度、可取消的流式复制，完成后才发布 firmware.ipsw，不覆盖既有文件。
用户启动的校验/解压申请 iOS27 的 BGContinuedProcessingTask；另有 BGProcessingTask
及短时后台租约衔接下载完成。系统撤回后台时间时在块边界停止并删除本次解压暂存，
保留原 IPSW，等待系统批准或返回应用后从校验重新处理；不承诺无限后台运行，
用户主动取消的任务不会自动重开。原始固件及已发布资源不清除。

运行页不显示导航标题，保留原按钮并新增关机。关机调用客体助手/设备电源流程，
只有客体 PMU 确认关机才请求退出引擎，不以直接终止进程冒充正常关机。进程仍只
允许启动一次 QEMU，关机后需重开宿主。设备屏幕嵌入按客体机型选择的矢量外框；
目前可启动的 n72 显示 iPod touch 2G 外框。Home、音量加减和锁屏/电源键发送真实
按下/松开，可长按；暂停、后台与引擎停止时释放，触控区域避开客体屏幕。
这些后台/导航/外框功能需要 iOS27 真机行为确认，离线文件检查不代替验证。

后续真机反馈仍显示旧运行页，截图未含来源提交号，不能据此认定用户装错包。
提供的新异常明确：通配符注册未能匹配 `ipsw.UUID` 提交，在 `beginPermission`
抛出 “No launch handler registered”，发生在原进度发布之前。改为注册与提交
共用明确的固定 ID，拒绝向未注册处理器提交，并把框架异常转为后台不可用状态；
校验开始先发布进度。Xcode 主机的实际准入 helper 检查重现不匹配并覆盖拒绝、
标识错误和异常返回，只算局部逻辑证据。运行页明确空标题并在重新显示时重设按钮；
宿主类及嵌入引擎 install-name 按提交区分，避免同进程多版本命中旧镜像的风险。
镜像复用仍只是待证实解释。显示名与首页含构建编号，运行页不添加标题文字。

运行页的导入图标接受 IPA，复制到宿主 Documents/ImportedIPAs 后核对原始 ZIP
的 Payload、Info.plist、可执行文件和最低客体版本。原包通过 agent 的有限分块
传入客体私有临时文件，然后由自有 ARMv6 小程序调用客体原生 MobileInstallation。
辅助程序用公开函数声明和自有 libSystem 链接声明构建，不分发旧 Apple SDK；
ARMv6 代码仍由 TCI 解释执行，并未把 IPA AOT 为宿主机器码。它只通过动态符号
查询系统 API，不使用客体地址或游戏版本特判。助手须支持 spawn，较大文件需 putpart；
安装服务拒绝、版本不符或助手未就绪时显示真实错误，不将复制成功当作安装成功。
安装过程有导入/传输进度，可取消；临时目录按 UUID 隔离，应用注册与存档由客体
安装服务管理。此路径不解密 FairPlay，也不保证超过客体系统/CPU能力的应用可用。
新辅助程序编译、结构和 ZIP 检查不代表已完成真机客体安装验证。

前台调度：单线程 TCI 的 `rr_cpu_thread_fn`、原生 GLES 工作线程和承载 QEMU
事件循环的宿主线程均请求 `QOS_CLASS_USER_INTERACTIVE`。事件循环处理共享输入队列、
设备事件和异步回调，因此触控、Home、锁屏、解锁及应用切换共同受益，不按操作类别
改变其语义。`FIRMWARE-THREAD` 记录设置结果及实际 QoS 查询。此策略共用于所有设备，
QoS 只是公开的调度请求，不能锁定性能核心或保证频率；物理核心及温控由 iOS 决定。
一个宿主解释线程也不等于一个客体处理器：同线程可能轮流执行板型创建的多个 CPU。
构建成功不证明真机延迟或吞吐量已改善。

2026-12-18 `Firmware-host(7).log` 来自 `d20e655`、iOS 27.2.1：启动约 90 秒后仍在
客体启动阶段；进程 CPU 在多个 5 秒区间约 66–104%，约等于占满一个宿主逻辑核心。
同期帧复制均值约 0.008–0.027 ms、CoreGraphics 图像创建约 0.056–0.078 ms，
宿主复制不是主要耗时。vCPU 与 GLES 线程实际查询到交互 QoS，说明提高 QoS 请求
没有解除单核 TCI 吞吐瓶颈。`1b0587b` 虽在额外参数里写入 `-O3`，构建日志显示
Meson 最后又加了默认 `-O2`，所以那版实际仍以 `-O2` 编译；不能视为有效的 O3 测试。
修正后由 Meson `optimization=3` 控制，并在打包前检查 build option 与 TCI 编译命令
的最后一个优化级别确实为 `-O3`。仍用单线程解释同一批客体指令，UIKit 与宿主界面
保持 `-O2`；新 IPA 真机日志才可说明运行效果。

公开的 UTM SE 与 ktemkin QEMU TCTI 说明给出无 JIT 加速路线：构建期把 AArch64 宿主
gadget 编进签名代码，TCG 翻译时只写 gadget 地址和立即数，运行时串接这些预编译操作，
不用生成可执行内存。本移植生成器在当前固定操作集上给出 1,166,903 个 gadget、6,735,119
条 ARM64 指令，名义指令体积约 26.94 MB；生成 C 源码约 323 MB，编译时间与 IPA 体积会增加。
我们已将该后端和 generator 固定到上游 commit 671b3cef，并在 `firmware/sources.json`
其中八个上游输入的 SHA-256 已锁定。QEMU 11 重做了 TCG target ABI，因此移植使用锁定
QEMU 11.0.5 的 typed TCGOutOp 接口作骨架，把支持的标量操作、TLB/慢路径和 helper 调用
接到构建期预编译的 gadget 地址流；客体指令仍只由解释器执行。打包前的静态闭合检查会
比对全部 62 个 typed TCG 描述符（42 个实现、20 个明确不可用项）、14 种条件码，并验证
32/64 位每种合法位段和边界值，共 18,942 个语义样例；helper ABI 也须与锁定 QEMU TCI 一致。
此后端已通过一次 xcode-27
打包。iOS27 真机日志先确认 `goto_tb` 的间接目标缺少解引用，修复后首个 TCTI block 已正常返回；
随后日志定位到未实现的通用 `goto_ptr`。当前补丁增加动态 stream-pointer gadget，并保留宿主汇编 clobber
修正。build 539 的状态页显示 vCPU 满载且 ARM 停在 0xC Abort 向量，GL context 为 0；这是客体没有继续启动，不是画面渲染慢。为下一次异常样本补充 IFAR/IFSR、DFAR/DFSR、SCTLR/VBAR 观测；同时恢复常见 8/16/32 位扩展的单 gadget 路径，任意位段仍用通用 lowering。新 IPA 尚待验证，不能据此宣称已流畅或已启动。向量、部分多结果与位域操作没有专用 gadget，依赖 QEMU 通用 lowering，
其覆盖面和各固件版本仍须实测。
来源：UTM SE [README](https://github.com/utmapp/UTM#utm-se)、
[ktemkin TCTI 后端文档](https://github.com/ktemkin/qemu/blob/with_tcti/tcg/aarch64-tcti/README.md)、
[TCTI gadget 生成器](https://github.com/ktemkin/qemu/blob/with_tcti/tcg/aarch64-tcti/tcti-gadget-gen.py)。

构建：主账号公开仓库 `ios.yml` 的 `firmware_only=true`，所有 job 为 `xcode-27`。
`scripts/firmware/build.py` 校验锁定源码摘要、Xcode/SDK27 与所选 TCI/TCTI 后端，
从 Ninja 真实链接闭包生成嵌入库。编译证据与客体启动结果分开记录。

引擎源代码：blake-lucas/qemu-ios（Chestnut Android共用后端），固定版本见 sources.json。使用 GPL 条款，
源代码与本仓库构建胶水一并提供；不包含 Apple 固件、SDK 或客体程序。

2026-12-19 的新真机截图显示，一个 n72 镜像因可选启动参数不规范被整份拒绝；另一设备
已输出 FTL 初始化成功，但 QEMU 主循环年龄、CPU sample 请求和 timer 计数随后停滞，宿主
UI 心跳仍运行。修复会过滤无效或超长的可选启动参数，只保留合法且能放进 iBoot 缓冲区的项，
必要的 serial=3 和 debug=0x8 始终保留，仍禁用客体签名绕过参数。

ARM 目标声明支持 QEMU MTTCG；新启动参数使用 thread=multi。它为客体现有的单个 vCPU
创建独立宿主线程，让 QEMU I/O 事件循环独立处理计时器、设备和异步请求，并使用上游
Darwin 交互级 QoS 请求。客体仍是一核，无 JIT，也不保证物理核心亲和性。新 IPA 尚待
iOS27 真机验证，不能据此宣称系统界面已启动。

2026-12-20 Firmware-host(17).log 确认 MTTCG 已实际启用 (mttcg=1, vcpus=1)；客体进入
76,302 个 TCTI 翻译块后停止增加，呈现序号为 3，主循环与计时器不再推进。上一诊断版错误地记录
itb->pc；ARM PC-relative TB 的该字段为 0。本批改为在每个 TB 入口用目标架构安全的
log_pc(cpu, tb) 取得真实客体 PC，并记录该 TB 的 guest instruction count。它会帮助区分
最后完成的客体代码位置与大 TB 内循环停滞；不改变客体执行语义。旧真机样本已证明不是
MTTCG 未生效，但尚不能单凭 frozen TB counter 判定是长 TB、客体异常循环还是设备 helper 阻塞。

2026-12-20 `Firmware-host(18).log` 对应 `bc4a202`：MTTCG=1、单 vCPU；FTL 已初始化，
`AppleBCMWLAN-1.25` 随后报告 common FUNCE 的解析长度错误，约 5.2 秒后 TB 计数停在
78,253，主循环、计时器和呈现序号也停止推进。日志17的 `guest-pc=0` 是旧诊断字段错误；
日志18已记录安全取得的最后 TB 入口 PC `0xc05e9ce0` 及该块 27 条指令。该 PC 是最后
进入的外层 TB 地址，链式 TCTI 执行可能在此后转入别的块，不能单独据此定位具体客体函数。

本批在 N72 的 BCM4325 CIS 中省略可选 common FUNCE tuple：日志错误字节与生成器发送的
common extension `00 00 02 32` 相符，且 QEMU 设备已有 `no_common_funce` 兼容开关，
iPad BCM4329 路径也在使用。构建门禁确认仅 N72 该初始化器启用此开关，同时保留 MANFID、
工厂 MAC、MAC FUNCE 以及每个 SDIO function 的 type-1 FUNCE。此项是针对日志证据的通用
CIS兼容修正，不按游戏或固件地址跳过执行；但日志中的警告尚未证明是唯一停滞根因。
必须继续以新 IPA 的 iOS27 真机运行结果判断，构建/静态门禁通过不代表客体系统已启动。

用户在 `OldNewFirmware-n72-cis-063fd97.ipa` 上的新截图仍显示 CPU 满载、主循环/定时器停滞；
TCTI 的外层 TB 计数在 72,568 停止，最后入口仍为 `0xc05e9ce0` / 27 条指令。它比
bc4a202 的 78,253 更早停止，因此 common FUNCE 修改未解决启动挂起。更关键的是，
TCTI 的 `goto_tb`/`goto_ptr` 可在一次 `tcg_qemu_tb_exec` 内跨多个 TB 直接链式执行，
外层计数和入口 PC 在链式执行期间不会更新；不能把重复 PC 当成挂起位置。

下一诊断批按 QEMU 通用 `-d nochain` 路径禁用 `goto_tb`，并用 `IT_PROF_STRICT=1`
禁用 `goto_ptr`，让每个客体 TB 回到 QEMU CPU 调度循环；客体 profiler 每 32 个样本
(每 128 次外层 TB 进入取一个样本)输出一次 top-8。此路径可能比链式解释慢，但能检查
TCTI 链接是否造成挂起，同时让 IRQ/事件循环重新获得执行机会并提供早期热点证据。
没有新包前不把此项称为已修复；新包若仍停滞，热点与逐 TB 心跳可区分长 TB/解释器阻塞。

2026-12-20 Firmware-host(19).log 是 64fedc1 新 IPA 的真机日志，确认启动参数实际含
-d nochain / strict profile。客体外层 TB 计数从约 4,483 万增至 9,181 万，约 15 秒间
PC 采样依次经过 iBoot、内核，随后安全采样落在 ARM FIQ 高向量 0xffff001c
(CPSR 0xa00001d1, FIQ 模式)，interrupt_request=0x10；该后续 guest TB 入口记录为
0xc05e9ce0 / 27 条指令。随后 TB、CPU sample、QEMU 主循环和 timer 计数一起停止，画面
仍只有 4 次呈现序号，GL context 为 0、agent 未启动。Wi-Fi common FUNCE 警告不再出现。
这表明 CIS 修正有效避开了该解析警告，no-chain 确实推进了更多客体代码，但系统仍未启动。
FIQ/timer4 是目前最有依据的停滞方向，尚不能只凭一张日志判断是 FIQ handler、timer IRQ
确认/重触发，还是最后一个 guest TB 的 TCTI helper 执行问题。

该日志含约 8.1 MB / 202,225 行，profiler 每 32 个采样窗口输出一次，在数千万 TB 下
造成大量同步 vCPU 日志写入。下一诊断包把 profiler 输出间隔调到 100,000 个采样窗口，
并硬性限制为最多 8 份 top-8 快照；仍每 128 次 TB 入口采样一次。额外在既有 5 秒安全
CPU 采样中记录 FIQ 模式下的 PC/LR/SPSR/CPSR、IRQ request、VBAR 和 SCTLR，不改客体状态。
这样保留早期与持续运行热点证据，同时避免反复打印占满日志。构建通过仍不能代替真机
启动验证；新的 FIQ 快照只会在 vCPU 能到达采样工作点时出现。
