# 用户指定的兼容目标和执行约束

- 唯一应用兼容目标为 iOS 27。禁止使用 Linux、Ubuntu、WSL 构建、运行或回归测试本项目，包括把 Linux 应用回放当作兼容性证据。
- 所有 GitHub Actions 检查、构建、打包任务必须使用 `runs-on: xcode-27`，不得引入 Ubuntu/Linux runner、容器或替代回放。
- 应用功能、画面、输入、场景切换和稳定性以 iOS 27 原生宿主、iOS 27 模拟器及用户真机为准。同一提交的 Windows/macOS 离线 CPU/ABI 检查只证明局部语义。
- 禁用 JIT 和客体 AOT，不越狱，不启动旧版系统。优先使用现代 iOS 的同类系统能力，必要时做通用兼容桥接。
- 修复应覆盖通用 API、ABI 和完整指令族，覆盖合法位宽、ARM/Thumb 编码、寄存器重叠等；禁止按游戏 PC、游戏名字或版本跳过执行/伪造成功。
- 修改 `runtime/` 覆盖层与 `scripts/`；不要直接修改固定的 `engine` 子模块或把 `build/runtime` 的临时修改当作源代码。
- 新 IPA 完成并校验后立即交付，其他验证继续。不能因自身某个回放未通过而扣住测试包，也不能以旧包替代新包。
- 用户已确认 Angry Birds 1.0 发射与双指缩放可用，不要反复把相反的离线现象当真机故障。
- 用户不采集日志；自行复现、采集诊断。不要启动子代理。
- 已交付 34b7ee0 的 Angry Birds 5.1.0 真机仍闪退，不能标成可用；Fruit Ninja 闪退未修；Jetpack Joyride 的 THE STASH 进入/返回与星星渲染需继续验证。

- 最新补充：用户确认水果忍者在 9880215 仍停在 Loading，不能称已修复。新一批 8 个原始 IPA（Doodle Jump、Office Mobile、Chrome 25/47、Apple Store、Fruit Ninja Free、Subway Surf、Temple Run 2）也必须保留为通用能力与原生回归目标。

- 2026-12-09 最新真机反馈：Angry Birds 5.1.0 在重装整个 OldNewiOS 后可以运行；旧包闪退保留为历史，不再把所有真机启动都判失败。重装同时清存档和宿主设置，根因未定，安装提交与关卡稳定性未确认。不得自动清除用户数据。

- 2026-12-09 最新真机反馈：Angry Birds 5.1.0 能运行但有遮罩阻挡；神庙逃亡 2 已能运行但没有重力感应。用户要求原版愤怒的小鸟各主版本回归，补最低 iOS6/7 样本；按真实 bundle ID/架构/MinimumOSVersion 核验，不把 Seasons 或 Angry Birds 2 冒充原版。遮罩、长启动黑屏与通用传感器仍需验证。

- 2026-12-09 存储要求：后续下载、构建包与输出使用 D:/OldNewiOS/outputs；已按用户要求永久删除之前41个 OldNewiOS 构建IPA，不进回收站。原始游戏IPA保留。神庙逃亡2新增真机故障：点击 MENU 黑屏，未修复。
