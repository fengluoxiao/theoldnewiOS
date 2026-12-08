# OldNewiOS

在现代 iPhone 上直接打开旧版 iOS 应用的实验性兼容器。**不启动旧 iOS，不需要越狱、JIT、调试器或针对应用的 AOT 转换。**

采用 ARM32 纯解释执行，并复用 touchHLE / HyperHLE 的 Mach-O 加载器、Objective-C 运行时及旧框架兼容代码。原生界面、触摸和图形输出沿用 Applesauce 的 iOS 移植。这里是独立衍生项目，不代表上述项目。

## 下载

打开 [GitHub Actions](https://github.com/fengluoxiao/theoldnewiOS/actions/workflows/ios.yml)，选择最近一次成功的构建，在 **Artifacts** 下载 `OldNewiOS-iOS27-…`，解压得到：

- `OldNewiOS-unsigned.ipa`：供正常重签安装的 arm64 真机包。
- `OldNewiOS-unsigned.ipa.sha256`：校验值。
- `build-manifest.json`：源码提交、Xcode/SDK 版本和执行后端记录。

IPA **未签名**，需要用自己的正常签名渠道安装。构建不需要上传开发者证书。安装后在应用内导入 IPA，或者通过“文件”将 `.ipa` / `.app` 放入应用的 `touchHLE_apps` 目录，再回到应用刷新列表。支持的应用可直接点击启动，无 JIT 开关。

## 当前范围

这是开发中的第一版，不是“所有旧 IPA 都能跑”的成品。

| 项目 | 当前状态 |
| --- | --- |
| ARM、Thumb、Thumb-2、VFP | 已接入解释器，覆盖部分指令；未知指令报错并记录 PC |
| Mach-O、应用资源、旧 Objective-C / 系统框架 | 复用固定版本的 touchHLE/HyperHLE 兼容层 |
| IPA 导入、图标和名称、启动、退出、诊断日志 | 原生 iOS 宿主已接入 |
| 不生成宿主机器码、不请求 JIT 权限 | 固定使用解释器；构建检查依赖图和宿主配置 |
| iPhone OS 1～iOS 7 的全面兼容 | **未实现**；长期目标，按应用补齐 API 和指令 |
| iOS 7 的 ARM64 应用 | **不支持**；本版仅 ARM32 |
| 任意旧应用的实际兼容性、帧率 | **未全面验证**；不能套用上游 JIT 版本的兼容评级 |

输入必须包含可解释执行的、已解密的 ARM32 可执行文件。只重签一个加密 IPA 不会使其可运行。应用的在线服务器、原有系统服务和缺失资源也需要分别处理。

解释器不等于旧版 UIKit 已完全兼容：本版优先复用现有 HLE；直接代理现代 UIKit 对象、继承和回调的更广泛桥接仍是后续工作。

### 优先使用现代 iOS 能力

只有客体 ARM32 机器码逐条解释执行；兼容 API 实现本身是宿主原生代码。iOS 上的图片解码优先调用系统 **ImageIO / CoreGraphics**，由系统直接生成预乘透明度的 RGBA 像素；编码数据通过只读借用交给 CFData，格式不支持时回退到旧解码器。原生路径的 PNG 行序、通道、透明度、JPEG 颜色及无效数据已在 Apple 运行器验证。

图形和音频输出已有宿主后端。UIView/Objective-C 对象和回调的通用原生代理尚未完成；旧对象的 32 位地址不能直接当作现代 iOS 的 64 位对象指针使用。后续按模块接入原生能力，并测量解码、跨桥和复制的成本，避免对小操作增加无意义的对象转换。当前不宣称原生路径已降低某个比例的内存或提高 iPhone 帧率。

**没有应用名称白名单**，可以导入其他符合输入条件的 IPA。能导入不代表能运行；应用依赖的指令、框架 API、服务和资源都需要可用。扩展兼容性以补齐通用 API 和执行语义为主，无需为每款应用另建执行器。

2026-12-08 使用官方 DRM-free 存档的 Touch & Go 1.1、Touch & Go LITE 1.2，实际运行本项目解释器：修正奇数单精度寄存器的 `VMOV` 解码后，两者均进入动态主菜单，连续渲染超过 1800 帧，未再出现原来的纹理尺寸死循环或物理断言。验证环境为 Linux/Xvfb/Mesa；**不代表已验证 iPhone 帧率、完整游戏流程或所有应用**。日志和截图见 [执行记录 #9](https://github.com/fengluoxiao/theoldnewiOS/actions/runs/47960903577)。

Angry Birds 原版 1.0 在 `f904c2e` 构建中已获用户真机反馈：弹弓发射、双指缩放正常。Linux 回放另已验证进入关卡、关闭教程；自动拖拽尚不能作为成功发射的证据。1.2、1.4 和最低系统为 iOS 6 的 5.1.0 继续分别验证，不能从 1.0 的结果推断它们可玩。版本、包校验值和验证范围见 [兼容性记录](docs/COMPATIBILITY.md)。

日志位于“文件 → OldNewiOS”：`touchhle-host.log`、`touchhle-host-previous.log` 和核心输出的日志。报告问题时请附**应用名称及具体版本、iPhone 型号、系统版本、构建提交、错误日志**。

也可点击应用列表或游戏右上角的诊断按钮查看、刷新和分享日志。宿主显示首次画面之前的等待状态；失败的客体断言会记录原因并停止，不继续执行已损坏的状态。

## GitHub Actions

工作流使用 **`runs-on: xcode-27`**，并检查实际 Xcode 为 27.x、iOS SDK 为 27.x，版本不符直接失败。每次代码推送构建真机 IPA，也支持手动运行并选中 arm64 模拟器打包。

构建首先运行独立 CPU 测试，再下载固定提交的运行时依赖，编译共享 SDL2、解释器兼容核心和 iOS 宿主。另有 Linux 任务检查完整框架运行时与解释器适配器的集成。Rust 依赖由 `runtime/Cargo.lock` 固定。Dynarmic 不进入准备后的源码或链接依赖；没有 TrollStore 打包模式，也没有动态签名或可执行内存权限。

## 本地构建

完整应用需 Apple Silicon Mac、Xcode 27、Rust stable、CMake 和 Ninja。无需旧 iOS SDK、旧系统镜像或固件。

```sh
git clone https://github.com/fengluoxiao/theoldnewiOS.git
cd theoldnewiOS
git submodule update --init --depth 1 engine
git -C engine submodule update --init --recursive --depth 1 -- vendor/stb vendor/openal-soft vendor/rust-sdl2 vendor/libxml2
brew install cmake ninja
rustup target add aarch64-apple-ios
bash scripts/build-ios.sh iphoneos
```

输出在 `dist/`。`scripts/prepare.py` 将固定版本运行时和本项目覆盖层合成到 `build/runtime/`，不会修改 `engine/` 子模块。覆盖层改动后，用 `python3 scripts/prepare.py --clean` 重新准备。

仅测试 CPU 时无需 Mac 或 iOS SDK，Windows / Linux 也可执行：

```sh
cargo test --manifest-path tests/cpu-harness/Cargo.toml --locked
python3 scripts/check_nojit.py
```

测试编译的是**实际发布用的解释器及适配器**，使用小型有界内存验证 ARM/Thumb 互操作、条件循环、VFP、SVC 宿主调用与返回、上下文切换、内存错误及链接器改写。它们不证明 UIKit 或某款游戏可用。

## 源码与许可证

本项目自有和修改的源文件采用 MPL-2.0；完整二进制及第三方组件各自遵循相应许可证。依赖提交与来源见 [THIRD_PARTY.md](THIRD_PARTY.md)，依赖源码可通过子模块准确获取。保留上游版权、资源许可证和原有许可声明。
