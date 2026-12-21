# 固件解释后端内部对照

此检查使用同一固定 QEMU 版本的两份独立源码，比较生产 TCI 和 TCTI 的
CPU／MMIO／LCD 功能。只执行公开手写 ARM 测试 ROM，不导入 Apple 固件、
IPSW、系统组件或应用 IPA，不修改用户镜像或存档。

在 Apple Silicon 的 Xcode 27 runner 上执行：

```sh
python3 scripts/firmware/cpu_integration_check.py \
  --work build/firmware/cpu-integration --backend both --extended
```

Windows 只检查源码与夹具契约，不执行客体：

```powershell
python scripts/firmware/cpu_integration_check.py --inspect-source QEMU_SOURCE --backend both --extended --work D:/OldNewiOS/outputs/backend-source-inspection
```

每个后端包含 14 组上游 PSR、ASID、同步、LDM 和 PMU 测试；扩展集增加
ARM1176／Cortex-A8 在 single／multi 两种线程配置下的 4 组 CPU 边界测试，
以及 iPod 模型在两种线程配置下的 2 组 LCD 测试，共 40 组配置。CPU 扩展
覆盖整数／标志位、移位边界、载入存储、ARM／Thumb 切换和 VFPv2。

LCD ROM 自己设置寄存器并写入两块互不重叠的显存，依次检查绿、蓝、红、
黄、青、品红、白色七帧；B/D/F 原地修改，C/E/G 在两页间翻页并提交。
每步等待真实虚拟 vblank，
再通过 semihost 输入等待宿主确认；不会依赖固定忙循环猜测截图时机。
像素来自 QEMU 的原始 PPM screendump，检查完整图像的准确颜色。它不验证
iOS 宿主帧发布、CoreGraphics 合成或真实屏幕呈现。

两套后端分别验证编译宏、Meson 选项、链接闭包、ROM 内容和完整客体输出。
比较时要求运行参数、固定硬件兼容环境、源码／ROM hash 和原始 verdict
一致；双方都失败、缺少输出或缺少参数不能算一致通过。任一后端失败后
仍保留并执行另一个后端，报告保存在 `evidence/integration.json` 及各子目录。

这些检查通过只能证明已覆盖的 CPU／设备路径没有出现差异，不代表固件
已进入桌面，也不排除未覆盖的后端或设备缺陷。iOS 27 EAGL 宿主检查是
另一项独立验证，不得与固件启动成功混为一谈。
