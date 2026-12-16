# 原版 iOS 9 UIKit 迁移状态

## 场景与客户端参数对象（源码批次，尚未执行）

新增 FBSSceneSettings/FBSMutableSceneSettings 与
FBSSceneClientSettings/FBSMutableSceneClientSettings，保留原版NSObject
继承关系、48/24字节实例和15个字段，供原版UIKit子类继续直接访问。
加上前批服务共85项FrontBoard方法ABI、5类实例布局与原始缓存核对无差异；
4项description-provider默认返回nil另由原始指令独立确认，不作为未知
接口的通用返回零处理。

参数对象保存原版frame/bounds、level、方向、前后台标记、遮挡矩形和扩展
设置；保留集合拷贝、mutable/immutable身份、派生字段与遮挡缓存失效。
遮挡按原版语义对归一化CGRect取包围并判断是否包含单位矩形，转发本机
CoreGraphics，并在每次结果边界转回ARM32 CGFloat；不改为猜测的屏幕
frame相交，也不把不连续的遮挡矩形擅自改成区域覆盖算法。

扩展设置、对象比较、浮点/矩形比较与哈希继续执行同一iOS9.3.2缓存里的
原版BaseBoard；未另写BSSettings。只读检查发现BaseBoard有61类、140项
C导入候选缺口，这些并非全部实际阻塞，也不能称原版BaseBoard已通过。
开发资源包新增原版BaseBoard的2个资源文件，保留相同cache SHA256：
D:/OldNewiOS/outputs/iOS9.3.2-original-UIKit-v8-development.zip，
242170042字节，SHA256=10b2995d6db36e401a1f44f47a9c5b88503259021e6a02ac0052ae7621720b1c。
该包仍是私有开发资料，尚不能作为可用新版交付，原有资源/歌曲/存档不清理。

专用公开夹具只检查不需要私有BaseBoard文件的字段、CGRect返回、集合
快照与CoreGraphics遮挡，原版BaseBoard本体、扩展设置、比较/哈希、
UIKit启动/显示不在其通过范围。当前夹具尚未执行。FBSWorkspace/client/
scene生命周期派发、场景transition context、NSIS、CAContext/CADisplay
和完整IME/clip仍需继续，没有可交付的新IPA。
实际重新生成并注入夹具的Windows整树类型检查仍仅有18项既有Apple/Unix
平台错误，0项新增错误；不是完整Windows构建通过。7483项方法的回调
源码检查critical为0。上述结果不代表原生执行或原版应用通过。

60d36e1已通过公开455/run49743655079/job153238001421：Xcode27.1/
iPhoneOS27.1原生服务、Swift、SDL、完整Rust设备入口与注入夹具检查
成功，Rust检查2分52秒；日志与来源/artifact摘要/本机内容已校验，位于
D:/OldNewiOS/outputs/original-uikit-sdk-60d36e1。只编译，没有执行夹具、
链接或运行完整App，也没有原版UIKit/Music启动或IPA结果。

另新增独立service_diagnostics_only公开检查模式：不编译解释器或安装
程序，不重置CoreSimulator或重挂runtime；优先使用已Booted的iOS27设备，
采集启动前后CPU/内存/磁盘、守护进程sample和内置launchctl探针。它用于
补齐原生安装阻塞的进程证据，不是修复已证实，也不能充当应用测试。

实际诊断456/a7d8293、457/44fe9da均在任何App安装/解释器启动前失败。
456选中model-specific iOS27.2/iPhone Duo；457改为成功元数据采集443
用过的generic iOS27.2/标准iPhone17。两轮都不重置服务、不修挂载，
bootstatus和内置launchctl仍超时；启动后主机ps/sysctl/sample也明显
变慢或超时，sample没有写出有效堆栈文件。机器为3核/7GiB/0 swap。
457的memory_pressure报告76%→72%→68%，不能据此把根因归为内存不足。
这证明当前环境连独立原生进程检查都没完成，不是旧应用运行证据；
具体系统/虚拟化/运行时根因仍未确定。停止继续重复这些云端尝试。
原始文本、命令耗时和来源/artifact校验分别保存在D盘
native-service-diagnostics-a7d8293、native-service-diagnostics-44fe9da。

## 当前窗口的 FrontBoard 应用服务（源码批次）

旧 FBSUIApplicationSystemService 直接继承 NSObject，不能替换为现代
FBSSystemService。新增真实宿主窗口的会话传输：SDL 在主线程交出自己的
UIWindow，原生服务弱引用该窗口，只查询其 UIWindowScene；不选取任意
key window 或 connectedScenes 的第一个场景，不申请第二个 FBSWorkspace。
原生通知观察者记录当前应用、该场景与该屏幕的状态变更，销毁时移除；
原生回调不保存 Environment，也不进入客体或伪造 guest launch 完成。

新增旧服务的 init/initWithQueue:、delegate/setDelegate:、方向、后台剩余
时间、背光读写及 dealloc。公开宿主 UIApplication/UIScene/UIScreen 提供
真实状态，CGFloat/整数按 ARM32 转换。保留12字节实例与两个原版字段，
队列持有、delegate 直接赋值；宿主会话未能建立时 initializer 失败，
无效背光请求不改用户设置。会话不会持有宿主窗口，worker 销毁也不使用
会死锁的 dispatch_sync。

26项现有/新增FrontBoard方法声明及上述字段/继承/大小与原版缓存独立核对
无差异。专用夹具增加实际宿主状态对照、原版字段、队列持有与 delegate
非持有检查；只注入CI检查树，不进入设备IPA，尚未执行。
实际重新生成并注入全部夹具的Windows整树检查仍为18项既有Apple/Unix
平台错误、0项本批新增错误；不是完整编译通过。7409项方法的回调源码
检查critical为0，不能替代回调执行和原生语义验证。
七项 badge/wake/suspend 服务入口仍明确缺失，workspace/client/scene
启动派发、NSIS、CAContext/CADisplay、完整IME/clip也未齐。此批不是
原版UIKit/Music启动或UI通过结果，没有可交付的新IPA。

628fd42随后通过公开454/run49728471456，唯一执行的original-uikit-sdk
job153188626735使用xcode-27，Xcode27.1/iPhoneOS27.1原生服务、Swift、SDL、
完整Rust设备入口及注入夹具检查成功；Rust检查耗时2分29秒。日志下载至
D:/OldNewiOS/outputs/original-uikit-sdk-628fd42，已核对运行来源、artifact摘要
及本机解压内容。夹具未执行，未链接完整App或运行原版UIKit，未生成IPA。

上批793c6fc已通过公开453/run49724732250：Xcode27.1/iPhoneOS27.1的
原生服务、Swift、SDL和完整Rust设备入口及注入夹具编译成功。日志位于
D:/OldNewiOS/outputs/original-uikit-sdk-793c6fc；没有执行夹具或链接/运行
原版应用。该结果不验证本节后续新增的FrontBoard代码。

## 可变 run / typesetter 构造与原版回调（源码批次）

新增 CTRunCreateMutableRunsWithStorageAndOptions、
CTTypesetterCreateWithRunArray，调用真实宿主 CoreText。原版传入的
字符串、双向文字级别和复制 run 三类函数指针继续执行 ARM32 代码；
字符串按 UTF-16 转换，bidi 指针在宿主转换缓冲区内保持寿命与身份，
复制 run 返回真实 native run 的独立 +1。原版返回单个 run 或数组
两种形式分别转换，允许 typesetter 的可选字符串与复制回调为 NULL。
不把宿主指针传给原版回调，也不自动 retain 原版 void* 用户上下文。

回调上下文不保存 Environment 指针；按当前客体线程查找同步帧。
run、line、typesetter 和各自独立保留的子对象共同持有回调绑定。
原版复制操作产生的新存储/绑定保留至 native 引用释放；共享已有绑定
时消耗额外引用，避免绑定持有自身。原版异常在 native 调用返回后恢复，
目标查找、临时 retain 与释放也包含在禁止 Rust panic 穿越 C 的边界内。

独立检查原版 _CTMutableGlyphStorage.initWithInterface: 发现：构造器
只有 initWithCount: 与失败路径 release 两项消息，_interface 在偏移24
直接存放借用参数；C 工厂也没有额外 retain，没有 dealloc/cxx_destruct。
此前桥接长期 retain 接口会改变此所有权并可能形成循环，现改为零化
弱槽，仅在执行同步回调时临时保留接口。失效目标不会变成另一个复用
相同客体地址的对象。原版接口的持有责任仍属于调用者。

专用原生夹具增加 UTF-16 代理对、CFIndex 70000 转换、bidi 缓冲区身份、
原始 void* 上下文与 +1 run 回调；字形夹具增加接口先于存储释放、地址
复用和带额外字段的派生类布局检查。全部只注入检查用生成树，不进入
设备 IPA。SDK-only 工作流也编译这些 C/Rust 夹具，不执行它们。

Windows 整棵实际生成/注入源码检查仍失败于18项既有 Unix/Apple 平台
接口；本批新错误为0，不算 Windows 完整编译通过。原版构造器所有权
检查报告位于 D:/OldNewiOS/outputs/glyph-storage-original-ownership.json。
尚无本批 iOS27 私有 C 签名、构造/回调行为、原版 UIKit/Music 启动或
UI 通过证据；这些仍需可运行的原生环境验证，不能以源码或编译替代。
FrontBoard workspace/client/scene、NSIS、CAContext/CADisplay、完整
IME/clip 等必要连接仍未齐，没有可交付的新 IPA。

## 原生检查 450–452 的实际结果

450 / 05e24cf：完整 iOS27.1 simulator app、原生 C/ObjC 服务和 Rust core
编译链接成功；专用测试代码也编入实际宿主。编译产物已下载、校验并
保存在 D:/OldNewiOS/outputs/native-runloop-compiled-05e24cf。

450 的独立对照程序在开机后编译超时；执行工具随后把编译移到开机前。
451 复用同一份宿主、保留源码和测试 hash 检查；独立 UIKit 小程序
编译成功，但 simctl install 60 秒超时，没有 scene 或解释器测试结果。

452 再次复用同一宿主，只在一次性 GitHub runner 上修复实际观察到的
fallback runtime 注册。watchOS27.0 / tvOS27.0 各有 Ready、Unusable
两份注册；按 runner-images15416 的方案从原始 DMG 做 APFS clone、
清理对应注册、重新注册为同版本 Disk Image，最终均为单一 Ready。
没有运行非 iOS 应用，没有修改本地电脑或用户资源，也未上传系统 DMG。

修复后独立 UIKit 小程序仍在 install 60 秒超时，因此不能将 fallback
挂载认定为本次安装失败的根因。四组接口测试均未开始，没有原版
UIKit/Music 的启动、渲染、输入或稳定性通过证据。停止重复相同的
云端安装重试；没有生成设备 IPA。结果与安装失败记录位于
D:/OldNewiOS/outputs/native-runloop-repair-28c9d6f。

## 最新：私有 CoreText line/run 连接（待原生行为验证）

新增原版 UIFoundation 使用的 9 个底层入口：CTLineCreateWithRunArray、
CTRunGetGlyphStorage、CTRunSyncWithStorage、CTLineSyncWithRuns、
CTRunGetInitialAdvance、CTLineCreateFromLineWithOffset、
CTLineCreateJustifiedLineWithOptions、CTLineSuggestLineBreakWithOffset、
CTLineSuggestClusterBreakWithOffset。它们转发实际 iOS27 CoreText 对象，
不实现 UIKit 控件、页面或文字布局策略。CFIndex、CGFloat、范围与
结构体返回分别转换；不把宿主指针写进客体。

原版构造器把 run 引用复制到内部向量，sync 重新计算已有 runs 的度量，
不会重新读取传入的 CFArray；桥接保留该语义。Get 规则的字形存储按
真实宿主身份复用，并由 run 持有；line、派生 line 与各独立 run 同时
持有回调需要的客体字形根对象，不建立父子引用环。sync 清除客体 Get
指针和已缓存 run 的快照。native 销毁先于回调目标释放。

构造、度量、绘制、同步与销毁都能建立按客体线程区分的字形回调作用域。
去除这些可重入路径中的嵌套宿主 autoreleasepool，避免客体 coroutine
交错完成导致 pool 出栈顺序错误。专用 CI 测试增加实际 Unicode/RTL/font
fallback 排版、9 项 ARM32 导出调用、存储身份、构造数组复制语义及释放
顺序；原有字形测试改为使用生产的通用回调作用域。

另修复可选 Facebook SDK 过滤规则误吞 Apple FBS 类的问题；原始缓存
75 个 FrontBoard 类均不再返回静默 nil 占位。这不等于实现了这些类。

原生检查仍有环境阻塞：449 完整 simulator host 编译链接成功，但安装
90 秒超时，测试没有开始。执行工具新增独立的原生 UIKit scene 作为
安装服务对照，记录 runtime 挂载状态；不自动删除或修改系统 runtime。
公开 runner 问题 15374 / 修复 15416 只能提供排查方向，尚未证明与本次
失败同因。没有新的原版 UIKit/Music 启动、渲染、输入或 IPA 通过证据。

CTRunCreateMutableRunsWithStorageAndOptions 的原版回调、
CTTypesetterCreateWithRunArray、FrontBoard 启动/scene、NSIS、CAContext/
CADisplay、完整 IME/Quartz clip 仍是必要缺口。不得把上述 9 个入口
或绿色编译称为完整迁移完成。

目标是在 ARM32 解释器中执行 iOS 9 原版 UIKit、CoreUI 和 UIFoundation
代码与资源，由通用 ABI/API 桥连接 iOS 27 的底层服务。没有启动旧系统，
没有 JIT 或客体 AOT。此分支尚未完成应用运行验证，不能作为已修复的版本发布。

## 已实现

- 原件来自已有的 iPhone4,1 / iOS 9.3.2 / 13F69 固件。
  原版 ARMv7 共享缓存 SHA256：
  `e9a749fe51f60cf5f973e29dfd78a495123afe49d95eaea61e992f11e64b9e45`。
- 完整 UIKit 镜像包含 1,810 个类；没有抽换单个控件的方法或应用地址。
  另选择 CoreUI 的 96 个类和 UIFoundation 的 66 个类。
- 资源打包工具保留 v6 内容并加入三个框架的 312 个原版资源文件，检查
  固件缓存一致性、框架 Info.plist、重复/越界路径、CRC 和内容摘要。
  开发资源包在本机 D 盘，原版系统文件不提交到公开仓库。
- `OriginalProviders` 按镜像路径和别名关闭同一框架的全部宿主类、函数和常量，
  覆盖类查询、普通/延迟链接、函数地址和动态常量查询；下层框架仍可桥接。
  已注册的原版类和原版导出继续优先解析。
- `RequiredOriginalImages` 使共享包的原版提供方要求不能被旧单应用包覆盖。
  选择一个完整的缓存集合，不混用两个缓存版本的重定位地址。
- 合成器和两种 EAGL 呈现资格检查读取原版 `UIApplication.windows`。
  窗口快照在整次回调期间保留，正常提前返回也会释放。原版 UIView 不再
  被当作 `UIViewHostObject`；图层布局进入原版 `layoutSublayersOfLayer:`。
- SDL 原生触摸入口复制实际 UITouch 时间、点击次数、类型和半径，与对应
  事件一起排队，再交给原版 UITouch / UITouchesEvent / UIApplication。
  不设 5/10 指触摸上限，不用 HLE 手势识别代替原版派发；处理客体取消
  和嵌套事件循环。关闭环境会清掉原生样本队列。
- 原版窗口的 firstResponder 控制本机 IME 激活，已提交文字、退格和回车
  进入原版 `insertText:` / `deleteBackward`。这不等于完整输入法协议已实现。
- GraphicsServices / BackBoard 的 13 项显示、仿射变换和时钟 API 使用
  宿主现有客体坐标空间。屏幕方向和设置参数按 iOS 9 实际浮点弧度 ABI
  处理；不能套用旧版公开逆向头文件中的 int 声明。
- 直接调用 Rust 的 UIApplicationMain / UIGraphics 上下文辅助函数也进入
  原版导出，避免绕过 dyld 策略形成两套图形状态。属性字符串绘制的颜色
  通过 UIColor.CGColor 读取，不再借用旧 UIColor 的内部记录。
- 启动前检查 24 项原版方法 ABI 和 4 项原版 C 导出；本机可用
  `scripts/check_original_ui_contracts.py` 从资源缓存批量复核。打包清单声明
  原版 UIKit 要求，IPA 校验同时检查 SDL 新桥接导出，拒绝旧缓存混入。

## 尚未完成的必要连接

字体迁移的新一批源码已加入独立 CoreText / Quartz 桥：实际 CF 字体、
描述符和 CGFont 的生命周期、类型与相等性；属性的 URL/字符集/级联描述符/
ARM32 矩阵转换；字体创建、复制、度量、字形查询和原生 Quartz 字形绘制。
具体 CF 字体的 ObjC 面继承原版 UIFont，原版工厂与布局继续运行，
不再从 CoreText 调回 UIFont 工厂。零点字体和客体线程默认字号分别处理。
同时修正 CGFontGetFontBBox 的结构体返回 ABI、文字状态与字体保存/释放。
这批源码尚待实际设备 SDK 的完整编译；不能称字体链或原版界面已通过。
公开工作流的 sdk_only 模式仅做 iOS27 设备 SDK / 整棵 Rust 检查，不运行
应用、不生成 IPA，避免把已知缺少启动服务的迁移包交给用户重复测试。

1. 原版 UIApplicationMain 的 FrontBoard / BackBoard / GraphicsServices 启动与
   事件服务入口；不能把这些入口统一返回零或伪造启动完成。
2. CoreText 字体和文字排版的实际编译与行为验证。独立字体桥已拆开
   UIFont 工厂循环；新批源码再将行、运行、排版器和文本框接到宿主
   CoreText，仍不能把这些源代码当作整条文字链已工作。原版 UIFoundation
   还引用 CTGlyphStorageInterface、CTRunCreateMutableRunsWithStorageAndOptions
   等私有可变存储/回调入口，这些尚未接通。
3. CAContext / CADisplay、Core Graphics、Foundation / NSISEngine 等
   底层入口及对象 ABI。当前仍使用已有 Core Animation 合成器；接入
   原版窗口并没有证明动画、合成和旧版外观已正确。
4. 完整输入法的 marked text、输入 traits 和旧键盘服务，以及宿主生命周期、
   显示变更与原版事件服务的连接。现有已提交文字通路不能代表这些通过。

静态报告列出 UIKit 的 605 个 C 导入缺口候选。候选可能属于可选路径或
动态提供入口，不能全部称为启动阻塞；已声明的其他入口也未因此证明语义正确。

## 证据范围

Windows 上的提供方隔离、资源集合选择与 ABI 比较测试共 9 项通过。
原始缓存的 24 项方法表 ABI 与 4 项必需 C 导出批量核验通过；完整输入、
显示和原生样本辅助文件在普通及 iOS cfg 下完成局部类型检查，消息宏仍用
替身。生成的集成模块通过语法解析和解释器约束检查。
尝试整棵运行时的 Windows cargo check 被本机缺少 dlltool 阻断，不能记为
完整编译通过。Xcode 27 的实际 SDK 编译尚未进行。
这些检查不证明 iOS 27 上原版 UIKit 能启动、渲染、输入或流畅播放动画。
迁移提交 bbeaab4 已通过公开 Xcode 27 SDK 检查（任务 436），
但没有产生可交付的新 IPA，也没有原版 UIKit 应用运行通过。
旧 v6 资源包不足以满足迁移版的 UIKit 要求；完整 v7 仍是开发资源包，
并不意味着应用已能启动。既有歌曲、客体存档和 v6 资源保持不动。

45a35f1 的真机截图仍明显错位，真机报告记录了约 19 FPS 和图层祖先查询异常，
不能把这个旧包称为原版 UIKit 验证成功。

## 2026-12-16 文字排版批次

新增 36 个 CoreText 导出并重路由 20 个既有入口，包含原生 CTLine/CTRun、
typesetter 换行、framesetter 路径排版、截断/对齐、字形/位置/advance/字符索引、
Get/Copy 的引用生命周期，以及 Quartz 行/运行/文本框绘制。文本按 UTF-16
代码单元和完整属性段转换，不把一个 Unicode 字符当作一个字形，不用手写
UIFont 排版，也没有新增任何应用页面或 UIKit 控件实现。

字体、颜色、段落和制表位使用带类型的数据转换。原版 NSParagraphStyle/
NSTextTab 的 getter 继续执行，宿主只消费这些属性；无法转换的属性明确
报错，不悄悄丢弃。Get 指针在所属对象存活期间保持地址，行、运行和字体
各自保持原生所有权，释放所属对象时回收客体数组与缓存。

根据 iOS 9.3 SDK 公开 CTLine.h 核对，CTLineGetTypographicBounds 即使在
ARM32 也返回 double，旧实现返回 CGFloat(float)；本批修正实际导出 ABI，
输出度量指针仍为 float。CFRange 的有符号范围、宿主 64 位 CFIndex 和
CGFloat 与客体 32 位布局分别转换。原版 CGPath 的全部路径动词与控制点
交给宿主，而非只取边界框或伪造单行。

准备生成与解释器限制检查通过。Windows 整树检查中，本批实际类型/访问
错误已修正，仍剩 18 个 Windows 不具备的 Unix 网络/Apple framework 错误，
因此 Windows 整树检查仍然失败。随后公开任务 436 在 Xcode 27.1 /
iPhoneOS 27.1 SDK 上完成原生 Objective-C/Swift、SDL 和完整 ARM64
Rust 设备入口检查，提交 bbeaab4 编译通过。原版 UIKit 启动、应用显示与
真机性能仍待验证；没有新 IPA。原始日志和提交校验记录保存在
`D:/OldNewiOS/outputs/original-uikit-sdk-bbeaab4`。

复核后另补原生字体引用的事务生命周期：即使客体属性快照提前释放，
字体也会一直保留到原生构造器消费完全部文字运行；各个失败返回也会释放。
这一小修在 3aa8fb7 / 公开任务 437 再次完成 Xcode 27.1 设备 SDK、SDL、
完整 Rust 设备入口检查，日志已核验并下载到
`D:/OldNewiOS/outputs/original-uikit-sdk-3aa8fb7`，没有运行旧应用或生成 IPA。
新增 `scripts/check_coretext_public_abi.py` 对照独立 iOS 9.3 公开头文件，
102 个已有/新增 CoreText/CGFont/CFAttributedString 声明 ABI 无差异；
没有提供公开头文件的私有入口单列为未核对，不能把声明相符称作行为通过。

本批没有完成 CoreText 私有 glyph storage 回调、CTRunDelegate 客体回调、
所有文字附件/复杂属性、Quartz 的完整裁剪状态、原版 UIKit 启动服务、
CAContext/CADisplay 或 NSISEngine。它们继续保留为必要缺口。

为选择下一批宿主接口，新增独立的 `backend_metadata_only` 模式：只编译一个
原生 Objective-C 采集应用，在临时 iOS 27 模拟器读取 35 个底层类的方法编码和
34 个相关 C 导出的可见性。它不携带客体程序或系统资源，不编译 Rust 主机，
不生成 IPA；常规设备打包与缓存路径不受影响。可见性不证明 C 函数的参数
ABI或行为兼容；方法编码仍需同旧 ABI 分别转换。

实际采集尚未成功：438 在 bootstatus 超时；439 已报告 Booted，但独立
进程 spawn 超时；改为正常 UIKit 应用生命周期的 440 也在 simctl install
超时。均已保存原始日志，不能声称取得了 iOS27 私有接口的方法编码。
停止重复这一类采集任务；设备 SDK 编译记录仍有效，应用行为没有通过。

## 公开字体工厂与字形入口补充批次

新增 20 项公开字体 API：带选项的工厂、字体/描述符的 family/traits/
variation/features 复制、按 UTF-16 范围寻找字体、字符集/支持语言/字体特性/
级联与本地化名称、字符串编码、连字光标、光学字形边界和原生字形轮廓。
实际轮廓由宿主 CTFontCreatePathForGlyph 生成，保留全部路径动词后按
ARM32 CGFloat 布局转换；没有写控件图案或应用布局。

变体轴等 CF 字典允许 NSNumber 键，新类型转换保留键对象类型和矩阵宽度，
不再将合法的数字键当作字符串或丢弃。复制零点字体且传入新描述符时继续
保留原来的逻辑字号；按原版工厂的线程默认字号处理新 factory options。

新增入口与现有入口共 122 项通过独立 iOS9.3 公开头文件 ABI 核对。
Windows 整树检查仍因 18 项平台接口失败，本批其他类型/借用错误已清除。
随后 bf5afd1 / 公开任务 441 在 Xcode27.1 / iPhoneOS27.1 SDK 完成
原生 Objective-C/Swift、SDL 和整棵 Rust 设备入口检查。原始日志及提交/
摘要校验保存在 `D:/OldNewiOS/outputs/original-uikit-sdk-bf5afd1`。
只有编译通过，没有实际字号/轮廓/字体回退或原版 UI 通过，没有 IPA。

私有接口另确认：CTGlyphStorageInterface 的默认方法虽为空操作，但对象
实例为 28 字节，包含 glyphCount 和 glyphs/advances/props/stringIndexes/
absorbedCounts 六个字段。原版 NSATSGlyphStorage 覆写全部 14 个方法。
仅添加无状态的同名基类会丢掉这些数据 ABI，不能作为修复；本批未添加它。

## 原版框架的事件循环接入批次

替换空的 CFRunLoopObserver 实现，按活动阶段、顺序、执行模式和 common
modes 调用原始回调；处理一次性观察者、嵌套循环防重入、回调中的失效和
上下文 retain/release。补 CFRunLoopPerformBlock、CopyCurrentMode 的真实
嵌套状态以及内层 Stop/WakeUp，源和定时器分别按注册模式处理。

CFRunLoopTimerCreate 改用实际 NSTimer 调度，修正主入口原来颠倒的
callout/context 参数，保留首次触发日期、间隔、顺序和 Create 所有权，
失效时释放上下文。定时器与观察者上下文各为 20 字节 ARM32 结构。
新对象只允许经过核验的类型访问，错误接收者不会生成 Default 假对象。
GS 的初始化、模式栈、循环和模态停止接入同一线程循环；事件回调注册
保存真实函数指针。本批没有伪造 launch 或 scene 完成回调，尚未接通
完整 GS 事件记录/HID 回调和 FrontBoard 场景启动。

51 项公开接口与独立的 Apple CF-1153.18/CFRunLoop.h 声明 ABI 核对无差异；
8 项额外 Retain/Release 兼容入口不在该公开头文件中，另列未核对。
生成与解释器约束检查通过。包含新回调探针的 Windows 整树检查仍因
18 项 Unix/Apple 平台接口失败，0 项本批新增的非平台错误；不是编译通过。
原生 iOS27 的独立 CF 对照与解释器探针已准备，尚未有执行通过结果。
UIKit 场景启动、NSIS、CAContext/CADisplay、私有文字存储等缺口仍保留，
没有新 IPA 或原版 UIKit/Music 界面通过证据。

## FrontBoard 队列与 dispatch 对象批次

原版 FrontBoard 会直接向 dispatch queue 发 retain/release 消息；以前的
整数句柄不是 Objective-C 对象。本批为队列、信号量和队列属性提供真实的
客体对象，将公开地址与内部调度 key 分开。main queue 的 C 全局与 getter
返回同一对象，同名队列保持不同身份；Create、延迟任务、待执行任务及
target queue 分别持有自己的引用。

dispatch_after 不再同步立即调用：一条复用计时 worker 根据实际单调/墙钟
deadline 投递到目标队列。空闲时停在信号量，更早 deadline 可唤醒它。
target 链保留 serial/main 执行域和 specific 查询，检测环及同步回调死锁。
补 context、finalizer 和 specific destructor；清理回调异步执行，不能在
持有 Rust 状态借用或已释放目标队列时进入客体。groups、sources、suspend
及并发 barrier 语义仍有既有缺口，不能称 GCD 全部实现。

FrontBoardServices 新增 FBSSerialQueue 的 17 个原版方法：指定队列或
主 run-loop modes、FIFO copied block、延迟任务、队列断言、可重入 pop、
enqueue semaphore 及队列/mode 的相等性。未伪造 FBSWorkspace、scene、
launch 或完成回调。17 项实际 Rust 方法声明已与本机原始缓存的方法表
核对 ARM32 ABI，无差异；报告在 D 盘 frontboard-serial-arm32-abi.json。

原生回归夹具增加实际多线程调度、重复 label、target/specific、deadline、
提前 release、清理回调与 FBS mode 交付检查。只在专用测试宿主中注入，
不进入设备 IPA。编译和执行分成两个 xcode-27 job，执行机恢复同提交的
完整编译包后校验清单，并采用已经成功采集元数据时的 Simulator 启动步骤。
此前两次完整宿主编译成功但模拟器未开机，不是这些 API 或原版 UI 通过。
此批仍待原生执行，没有新 IPA、原版 UIKit 启动或 Music 界面通过。

实际公开验证 446 的完整模拟器宿主编译、链接成功；独立新执行机上的
27.0、27.2 都在 bootstatus 120 秒超时，尚未安装应用。447 复用同一宿主，
验证 artifact 摘要、生产源码和探针契约完全一致后先试 27.2，仍然开机
超时；没有执行任何解释器回调。这两轮不算原版应用或新 API 行为通过。
日志及完整编译包已保存在 D 盘，停止无依据重复开机测试。

## 字形接口存储与原版子类回调

ObjC 模板现可声明经过核验的客体字段，而非把所有宿主类实例都缩为一个
isa 指针。继承时保留 superclass 实际大小，字段提供同一份 offset cell、
类型、对齐与 introspection 记录；声明越界、重叠或与类型宽度冲突会拒绝。
这是一项通用对象 ABI 能力，不按应用、版本或执行地址修补。

CTGlyphStorageInterface 保留 28 字节及 6 个原版字段；14 个基类方法遵循
原版抽象默认行为，实际修改仍派发到原版 NSATSGlyphStorage 等子类。
6 个字段、14 项旧方法和抽象返回行为已从原始缓存独立核对。原生代理的
14 个 C 方法声明又与实际 iOS27.2 采集的方法编码核对，无差异。

新增 CTGlyphStorageCreateMutableWithInterface / GetInterface / GetRefCon /
SyncWithInterface 四个旧入口。创建和同步交给宿主 _CTMutableGlyphStorage；
宿主 proxy 保留真实现代基类，将 CGFloat、CFIndex、数组与范围按宽度
转换，调用客体原有子类回调后更新原生数据。旧 GetRefCon/GetInterface
实际都发送 refCon，返回的是原版 interface 对象，不能把 ARM64 原生指针
直接交给客体。native proxy 不保存 Environment 指针，回调只在同步调用
作用域使用当前上下文；异常先返回 Rust 边界再恢复，避免跨 C 栈展开。

当前只接存储生命周期和这四个入口。CTRunCreateMutableRunsWithStorageAndOptions、
可变 run/typesetter/line 全链仍缺；未来 run wrapper 必须继续持有 guest
storage 以保留原版接口和 copy 的生命周期。跨线程异步字形回调、转换复制
开销及实际文字结果未验证。不能称完整 UIFoundation、排版或原版 UI 可用。
新代码尚待此批 Xcode27 SDK 编译与真正 iOS27 行为检查；不生成已知缺少
完整启动链的设备 IPA。原有资源、歌曲和存档不清理。

367f9c5 随后通过公开 448/run49686683730：Xcode27.1 的原生服务、Swift、
SDL 和完整 Rust 设备入口均编译通过。日志已下载至 D 盘。该轮没有运行
应用，也没有生成 IPA。

后续检查发现原生可变存储会缓存 interface 数组指针。更新数据现会复用
同长度 NSMutableData，结构调整后将旧缓冲保留到同步结束。回调作用域
按客体 ThreadId 管理，并随解释器线程切换选择，支持交错结束；不能仅用
宿主 OS 线程的一条 TLS 栈，也不能让 OS autorelease pool 跨越客体让出执行。
这批修正仍待原生执行，不能套用 448 的旧源码编译结论。

原生夹具分三个独立进程检查运行循环、dispatch 和字形存储。字形用例
实际调用宿主可变存储，检查 28 字节客体继承布局、32/64 位数据、缓存
指针、插入、复制生命周期和交错回调。独立用例分别保留结果，失败不
屏蔽其余用例。新环境选择从实际清单核验出 SDK27.1 对应的预备 iPhone Duo，
仅尝试一个兼容 iOS27 运行时。这是与此前冷启动 iPhone17 不同的有界
环境验证，不是模拟器超时根因已确认。
