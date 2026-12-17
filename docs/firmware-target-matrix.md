# 固件目标版本与设备板号

核对日期：2026-12-17。固件下载表的来源是 `https://api.ipsw.me/v4`，文件本体仍只从
Apple CDN 下载。以下 iOS 7/8/9 项来自 iPhone 5,2 的 Apple Restore IPSW；通过 HTTP Range 实际读取 ZIP 中的
`BuildManifest.plist`，核对 `SupportedProductTypes`、`BuildIdentities[].Info.DeviceClass` 与原始清单 SHA-256，
本次没有下载整份固件。

| 系统 | Build | 产品类型 | BuildManifest 板号 | Apple CDN SHA-256 |
| --- | --- | --- | --- | --- |
| iOS 7.1.2 | 11D257 | `iPhone5,2` | `n42ap` | `aacf7b64562726a1f09a5153ac124e7f9b2e4039e8c0ac188824584ea7c17094` |
| iOS 8.4.1 | 12H321 | `iPhone5,2` | `n42ap` | `9757457a242e9e3ce613a10a671e464631777b7d347c7b47c281c8ec1f1d0668` |
| iOS 9.3.5 | 13G36 | `iPhone5,2` | `n42ap` | `c190b7b80508f425bf17957afea92a8bfc12d9aca3bfe57e3ecc431681f7b868` |

产品类型不能只凭市场名称推板号：iPhone `5,1` 的上述 iOS 7.1.2 IPSW 声明
`n41ap`，iPhone `5,2` 声明 `n42ap`。当前 QEMU 机器表只有 n42ap，因此目录已改选
5,2。构建脚本会逐项检查 catalog 的预期板号与 QEMU 产品路由一致，防止将 n41 固件
送入 n42 设备模型。

三个版本使用同一 n42ap / iPhone 5 A6 机器族，但每份 IPSW 仍须按自己的
BuildManifest、内核、恢复 ramdisk、组件密钥及系统卷参数处理。上游 Chestnut
`lighttouch-firmware` 的固定参考提交 `e9b8d8e2e00014c8911d6c64c9c5c1d081d5a1f0`
将 N42 准备拆成：解密并生成系统/数据卷、构造 A6 PPN NAND、启动该 IPSW 的
恢复 ramdisk 将卷写入客体 NAND、再运行首次启动/封存。NAND 几何只验证容器形状，
并不能代替这些恢复和首次启动步骤。

公开的 `nobbele/FirmwareKeys` 固定提交 `74fd468affa2b522f3b69b04a9c34ba6b998fabe`
包含这三个 build 的各 17 个 key 条目。16 个 AP/IMG3 条目使用 32 字节 IV 与 64 字节
key；RootFS 条目把 36 字节 VFDecrypt key 放在 `iv` 字段，这是该数据源的格式。
三份清单中每份 n42ap Erase identity 有 20 个条目。扣除 OS/RootFS 和 BasebandFirmware，
并合并内容路径相同的 RestoreDeviceTree、RestoreKernelCache、RestoreLogo 别名后，实际
独立 AP/IMG3 组件为 15 个；公开 key 资源中的 16 个 AP key 不意味着清单会用到 16 个。
夹具 tests/fixtures/n42-buildmanifest-contract.json 保存了这三份原始 BuildManifest 的
SHA-256 及对应身份条目，离线覆盖率测试用这些实清单数据校验别名和缺 key 的分母。

这只证明公开解密材料可被核验，不代表 Baseband Mav5、系统卷、PPN NAND 或恢复 ramdisk
已经在宿主生成。IPA 内只携带这份公开元数据，不携带 IPSW 或密钥外的固件材料。

当前 iOS27 IPA 的首页下载/解压和清单检查**仍没有实现上述 IPSW → 可启动 NAND 的
准备流程**。源代码有 n42 KBoot 运行路由，但该路由尚未构建或在真机启动验证；新目录
项也只是正确的下载候选，不能称为可启动 iOS 7/8/9 镜像。

## iOS 16–26

这是不同的执行目标。现有 [Henge/iDroid 调研](ios16-26-userspace.md)确认 Henge
运行的是虚拟 Mac 客体并依赖 ARM64 JIT，iDroid 是 Android/Linux 用户态兼容层并会
写入/执行 SVC 跳板。两者都不能直接满足本项目的 iOS27 普通 App、无 JIT、无客体 AOT
约束。iOS16–26 若采用用户空间路线，需要另建 arm64/arm64e 解释执行、dyld shared
cache、Mach/BSD 内核接口和系统服务兼容层；目前没有可运行实现，也不由这三份旧 IPSW
目录覆盖。
