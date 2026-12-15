# 原版 iOS 9 UIKit 迁移状态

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
2. 独立的 CoreText 字体桥。原版 UIFoundation 的 UIFont 字体工厂调用
   CTFontCreateWithFontDescriptor，当前 CoreText 实现又调用 UIFont 工厂，
   静态链形成循环。字体创建、描述符、度量、字形和底层对象必须直接
   连接宿主文字服务；不能继续把原版 UIFont 当作 UIFontHostObject。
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
本迁移尚未启动新的 Actions，也没有产生可交付的新 IPA。
旧 v6 资源包不足以满足迁移版的 UIKit 要求；完整 v7 仍是开发资源包，
并不意味着应用已能启动。既有歌曲、客体存档和 v6 资源保持不动。

45a35f1 的真机截图仍明显错位，真机报告记录了约 19 FPS 和图层祖先查询异常，
不能把这个旧包称为原版 UIKit 验证成功。
