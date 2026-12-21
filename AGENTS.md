# 用户指定的兼容目标和执行约束

- 2026-12-21 log26 后续：修复生产 TCTI memory selector 已取叶子后 emitter 又作二维索引的错误，改为直接发射叶子。Windows 离线真实 selector/emitter 99,090,432 组合通过；旧双索引负对照正常 exit 2。校验458张生成访存表/117,248叶、68张MMU表/408项。此证据仅验证选择和stream，不等于gadget语义或固件启动；Xcode27原生构建与客体启动须分别报告。IPA先上传交付，再同runner跑不含Apple固件的ARM ROM集成检查。
- 2026-12-21 Firmware-host(27) uses c87ee14. It reports `BSD root: disk0s1`, HFS `/`, `launchd[1] has started up`, mDNSResponder, configd Wi-Fi and joined `qemu-ios`; periodic async CPU samples and realtime timer fire/ack progress. This is substantially past iBoot, but no SpringBoard marker appears; `presented-serial=3` stays flat and the QEMU iOS framebuffer hook never logs `[boot] first lit frame`, so visible guest pixels are not proven. Do not call this full boot or assume a CPU deadlock. Trace/inspect guest LCD scanout/backlight and launch-to-SpringBoard path statically before deciding on another package. In the separate post-package ROM job, Meson failed before any ROM because cpu_integration_check.py cleared inherited SDKROOT without selecting macOS; set and validate SDKROOT via `xcrun --sdk macosx --show-sdk-path`.
- 2026-12-21 standalone ARM ROM integration follow-up: explicit macOS SDKROOT fixed the Meson linker sanity check. Next check exposed a false negative in cpu_integration_check.py because Meson's true TCTI boolean was emitted as an empty `#define CONFIG_TCG_THREADED_INTERPRETER` rather than `... 1`; accept either true form while continuing to reject the undefined form and any interpreter/HVF definition.
- 2026-12-21 ARM ROM integration now builds QEMU and passes iPad Cortex-A8 ROMs. iPod ARM1176 ROMs exited before executing due the machine's default AMC `decode` mode requiring libavcodec, deliberately absent from this CPU-only build. Set `amc-mode=handshake` only on the iPod ROM test machine argument; do not misreport these as TCTI CPU failures.
- 2026-12-21 Xcode27 ROM integration run 565 passed after selecting the macOS SDK, accepting Meson's empty-define boolean, and setting iPod bare-ROM `amc-mode=handshake`. All 14 board/thread combinations passed: PSR and ASID on ARM1176 iPod-Touch and Cortex-A8 iPad1; sync/LDM/PMU on both; single and multi TCTI. Evidence is in `D:/OldNewiOS/outputs/firmware-cpu-integration-2ab2856`; it does not execute Apple firmware, test iOS27 application behavior, or prove guest OS boot. Firmware-host(27) remains a dark/low-luminance frame issue; no safe PMU/LCD fix is proven yet.
- 2026-12-21 log27 LCD follow-up: pinned `ipod_touch_lcd.c` explicitly says unknown controller status reads can leave iOS 3.1.3 AppleM2TVOut/SpringBoard waiting and already provides `IT_LCD_READY` for those MMIO reads. Commit `fix/firmware-crash-fix` adds `IT_LCD_READY=1` before qemu_init alongside separate mixer/SDO `IT_TVOUT_READY=1`, and receipt/verifier disclose this as generic unknown-status compatibility, not full LCD modeling or a brightness override. Build and true device validation pending.
- 2026-12-21 log28 exact-format audit: pinned QEMU LCD outputs x8r8g8b8 / little-endian B,G,R,X with X zero; iOS main.m previously told CoreGraphics it was premultiplied-first alpha. Changed the CGImage descriptor to 32Little + alphaNoneSkipFirst, retaining guest RGB and ignoring unused X, with a native CoreGraphics pixel oracle in firmware-frame-pool.m and receipt/verify format contract. This fixes host alpha interpretation only and cannot fix frames whose guest RGB are themselves dark. Xcode27 build and user-device boot validation pending.

- 2026-12-21 最新流程要求：用户明确授权并要求多子代理并行定位（“swarm it，mega cook”），覆盖此前禁止子代理。先用已有日志、源码和网上上游资料定位并集中修复启动回归，不再交付仅为让用户反复采日志的诊断版。关闭统计或增加日志不能称为启动修复；原生构建成功不等于客体进入桌面。允许评估替换 QEMU，必须先比较依据和保留用户镜像、存档。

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

- 2026-12-21 用户针对固件启动故障明确要求“swarm it，mega cook”，本轮已授权子代理并行只读/定向工作；该授权覆盖上一条禁止子代理。
- 2026-12-21 `Firmware-host(25).log` 对应 iOS 27.2.1、提交 c7033b8、同一 34EB... NAND 目录，约40秒停在 iBoot staging 后，无kernel/root挂载/launchd。第一条TCTI返回 low bits 3 即 `TB_EXIT_REQUESTED`；这并不代表 guest iBoot TB 已执行。CPU约100%，首次 async CPU sample request 未观察到完成，QEMU realtime timer 无fire/ack。日志没有 panic 或异常栈；BQL死锁只是可能性，不可断言。`tb-age` 和 stream 字段未采样时无效，外层TB计数每128次发布。
- 2026-12-21 固定QEMU `tcg/tcg-op-ldst.c::tci_extend_addr()` 仅在 `CONFIG_TCG_INTERPRETER` 下把 i32 guest memory address 零扩展到 i64；TCTI miss了同等guard，而TCTI gadget/helper均消耗64位地址。`patch_tcti_address_abi()` 已加入 TCI/TCTI共享guard，实际源码提取的8192例地址测试已接入原生runner。它是确定的通用ABI缺口，但 log25 尚不足证明它单独导致这次停滞。提交/IPA/真机验证待完成。
