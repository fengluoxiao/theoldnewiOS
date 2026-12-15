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

## 尚未完成的必要连接

1. 原版 UIApplicationMain 的 FrontBoard / BackBoard / GraphicsServices 启动与
   事件服务入口；不能把这些入口统一返回零或伪造启动完成。
2. 原版 UIWindow 和宿主显示/图层连接。目前宿主合成器仍从 HLE UIWindow
   列表获取根层，原版 UIKit 不会填充该列表。直接增加资源包仍可能全黑。
3. 宿主触摸、键盘、屏幕和生命周期事件到原版 UIKit 的事件 ABI。
   当前 HLE UITouch 路径不能直接用于原版对象的内部布局。
4. 原版 UIKit 对 Core Animation、Core Graphics、Foundation / NSISEngine 等
   底层入口的 ABI 与对象所有权桥接。

静态报告列出 UIKit 的 605 个 C 导入缺口候选。候选可能属于可选路径或
动态提供入口，不能全部称为启动阻塞；已声明的其他入口也未因此证明语义正确。

## 证据范围

Windows 上的提供方隔离与资源集合选择测试 7 项通过；生成模块通过语法解析和解释器约束检查。
这些检查不证明 iOS 27 上原版 UIKit 能启动、渲染、输入或流畅播放动画。
本迁移尚未启动新的 Actions，也没有产生可交付的新 IPA。

45a35f1 的真机截图仍明显错位，真机报告记录了约 19 FPS 和图层祖先查询异常，
不能把这个旧包称为原版 UIKit 验证成功。
