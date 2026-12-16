# 固件模式（实验阶段）

宿主仅 iOS27，CPU 使用 QEMU TCI 解释执行，无 JIT、客体 AOT 或额外签名权限。
系统界面由客体固件提供。独立 bundle ID，保留原 OldNewiOS 的资源和存档。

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

构建：主账号公开仓库 `ios.yml` 的 `firmware_only=true`，所有 job 为 `xcode-27`。
`scripts/firmware/build.py` 校验源码摘要、Xcode/SDK27、CONFIG_TCG_INTERPRETER，
从 Ninja 真实链接闭包生成嵌入库。编译证据与客体启动结果分开记录。

引擎源代码：samhenrigold/qemu-ios，固定版本见 sources.json。使用 GPL 条款，
源代码与本仓库构建胶水一并提供；不包含 Apple 固件、SDK 或客体程序。
