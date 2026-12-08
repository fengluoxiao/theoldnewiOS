# 实测记录

更新于 2026-12-08。记录区分菜单、实际关卡、用户真机反馈；CI 的 `startup_passed` 只证明首帧、渲染循环、无致命诊断及输入注入成功，不能证明完整游戏可玩。

| 原版 Angry Birds | 客体最低系统 / ARM32 架构 | 当前证据 |
| --- | --- | --- |
| 1.0 | iPhone OS 3.0 / ARMv6 | `f904c2e` 的 Xcode 27.1 真机包获用户反馈：弹弓发射、双指缩放正常。型号、系统版本和完整关卡流程未记录。Linux 回放进入首关并关闭教程；发射回放待完善。 |
| 1.2.0 | iPhone OS 3.0 / ARMv6 | Linux 回放已关闭 Crystal 弹窗、选择章节和关卡，进入首关并关闭教程。尚未验证发射或完整通关。[记录 #39](https://github.com/fengluoxiao/theoldnewiOS/actions/runs/47984924000)。 |
| 1.4.0 | iPhone OS 3.0 / ARMv6 | Linux 回放已进入首关并关闭教程；尚未验证发射或完整通关。[记录 #41](https://github.com/fengluoxiao/theoldnewiOS/actions/runs/47986712989)。 |
| 1.5.3 | iPhone OS 3.0 / ARMv6 | `0de3eed` 的 Linux 启动测试持续 60 秒；截图确认菜单和大力神鹰提示窗，尚未验证关卡操作。[记录 #43](https://github.com/fengluoxiao/theoldnewiOS/actions/runs/47988214978)。 |
| 5.1.0 | iOS 6.0 / ARMv7 | `0de3eed` 已提交首帧并达到 60 帧，但随后遇到未实现的 VADDHN，因此启动回归仍失败。补齐该指令族后继续实测。[记录 #42](https://github.com/fengluoxiao/theoldnewiOS/actions/runs/47988209799)。 |

5.1.0 包同时包含 ARM64；当前运行时选择其 ARM32 切片，未实现 ARM64 客体执行。测试包均检查了 bundle ID 为原版系列和 ARM32 切片的 `cryptid=0`；不能只按存档文件名判断 Free、Rio 等产品。

| 版本 | 测试 IPA SHA-256 |
| --- | --- |
| 1.0 | `34015568a02ec395da034b8d031764a9c439dbf89d8f8830fca966abf0ccb89c` |
| 1.2.0 | `b56f28f22a7cafa41f933e148707d1f2195aa0ecf2dd42e002ac191140761d85` |
| 1.4.0 | `4152fc868d60d49b0ce1f010d24693f190f328165fb34b9d9f48928f07778b17` |
| 1.5.3 | `14491d45d3d5579b7fb9a00b349016a7954adf69ade8d508190f17113c37dd26` |
| 5.1.0 | `e149aa90263ddf83b5e13708886a335b565c9ff2572bf56e8a727272548702a4` |

当前系统原生图片解码、ARM 指令和 UIKit 生命周期的修复按 API/ABI/指令语义实现；测试回放坐标只用于操作各版本界面，不进入游戏运行逻辑。相同图形 API 的游戏也可能依赖不同指令、系统服务及资源格式，需要扩大实际样本验证。

用户提供的六个应用已加入同一内核的独立沙箱批测，截图和日志逐项检查；本轮新增修复不使用应用名称或 PC 白名单。初次测试使用 `18b5a63`，第二次使用 `a17e88b`，各包隔离运行，第二次额外点击菜单。继承的上游框架仍含部分应用兼容处理。

| 应用 | 第二轮 Linux 实际画面 / 故障 | 真机证据 |
| --- | --- | --- |
| Cut the Rope 1.9 | 点击 Play 后显示选盒子界面；尚未验证关卡 | 用户报告不能正常打开，未验证修复 |
| Plants vs. Zombies 1.0 | 点击开始后显示 NEW USER 命名框 | 用户报告加载很慢，最后卡在加载动画；不能标为真机通过 |
| Cut the Rope Lite 1.2.2 | 主菜单可见；存在大量 GL_INVALID_ENUM 诊断，继续检查 | 待测 |
| Fruit Ninja 1.3.1 | 越过 ARMv6 内存屏障后，正则捕获参数异常，继而 PHInvocation 空指针故障 | 待测 |
| Jetpack Joyride 1.3.5 | 越过 PKHBT 后遇到尚未实现的 ARM MLS | 待测 |
| Twitter 3.2.1 | 无致命日志但截图全黑；即使自动首帧标记通过也不算启动成功 | 待测 |

候选 `a17e88b` 已使用 Xcode 27.1 打包交付。针对真机差异已增加 iOS 27 模拟器测试，沿用实际 Swift 宿主、SDL、Apple 图片解码和图形后端；不能将 Linux 结果代替真机结果。原生键盘沿用 SDL 的系统 UITextField，普通输入不禁用键盘扩展；中文及补充平面字符的回传/删除正在新增回归，第三方键盘的真机候选输入尚未验证。

| 应用 | 包内版本 / 最低 iOS | 输入文件检查 |
| --- | --- | --- |
| Cut the Rope | 1.9 / 3.0 | 原 ZIP 目录截断；恢复全部完整 local entries 并逐条校验 CRC |
| Plants vs. Zombies | 1.0 / 2.2.1 | 同上 |
| Cut the Rope Lite | 1.2.2 / 3.0 | 原 ZIP 校验通过 |
| Fruit Ninja | 1.3.1 / 3.0 | 原 ZIP 目录截断；恢复全部完整 local entries 并逐条校验 CRC |
| Jetpack Joyride | 1.3.5 / 3.1.3 | 原 ZIP 校验通过 |
| Twitter | 3.2.1 / 3.1 | 完整应用 entries 已恢复；损坏的商店封面 iTunesArtwork 未保留 |

六包均含 ARM32 且相应切片 `cryptid=0`。原始用户文件没有修改；恢复 ZIP 仅解决容器读取问题，不代表应用已启动。测试二进制存于私有测试仓库，不进入此公开源码仓库。候选宿主 IPA 在每批修复构建完成后提供，不等待所有应用通过。

多点触控：`a58685c` 在完整 UIKit 运行时的 Linux 测试中通过双指身份、移动与静止阶段、独立取消、单点视图保留首指，以及触摸结束后视图引用计数恢复检查；[执行记录 #33](https://github.com/fengluoxiao/theoldnewiOS/actions/runs/47981829165)。真机的系统取消触摸流程尚未单独测试。
