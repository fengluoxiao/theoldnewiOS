# M0 AArch64 target build status

第596次公开 xcode-27 构建已成功完成独立 qemu-system-aarch64 target。

- Run: 50964664708
- Commit: 822d2b31244b0685e64fce99446b26c9ed5870ec
- Artifact ZIP SHA-256: 9af500c7a2977966dc30d2db492ec116a57cce0aaf9d20259d5256996f6bd780
- QEMU pin: caccc2bd009c066718695ef20ac83e3541c45fcb
- Target: aarch64-softmmu
- Output: qemu-system-aarch64
- Mach-O: arm64 executable, MH_MAGIC_64, PIE, TWOLEVEL
- Binary SHA-256: 89c72e88ffc79d47efce8e23457eb371bf3ebf483a101fc6c2d1258f761ab3a9
- Size: 40,209,632 bytes

The build used -Dpvg=disabled for the bootstrap target, macOS deployment
availability 26.0 for the legacy source, and explicit Homebrew OpenSSL include/
library paths. The old PVG display source is not part of this bootstrap target.

This proves target configuration, compilation, linking and Mach-O inspection only.
QEMU was not executed, no iOS app dylib was linked, and no Apple firmware,
kernelcache, keys, trust cache or protected preparation path was loaded.

Next milestone: embed the standalone binary as a separate iOS27 Simulator host
library/entry, load the authored AArch64 ELF64 ROM, and verify A/B/C semihost
output and guest exit. The existing ARM32 qemu_ios_main/iPod machine remains
separate.
