# Experimental iDroid Metal over Kernarium Venus

The compact image can opt in to headless iDroid Metal for `SBRendererService`.
The desktop compositor and vsock panel stay on the existing CPU path. Neither
packaging the payload nor seeing a Venus capset proves a rendered Metal frame.

## Build Inputs

Build the Linux GPU service against the same iDroid-patched Reims headers and
libraries as its iPhoneOS bundle. Use the iDroid revision pinned in
`firmware/sources.json` and that revision's `gpu/sources.lock`. Build the bundle
with Xcode and `IOS_MIN=18.0`; do not reuse the Android APK's Bionic GPU daemon
or a bundle whose deployment target exceeds iOS 18.7.13. Use the arm64 Venus
ICD from the pinned Kernarium Vulkan runtime, not a software ICD.

Pass `--vgpu-runtime <directory>` to `kernarium_linux_rootfs.py --compact` in
addition to the normal inputs. The directory must contain:

- `gpu-host` and `reims-vgpu-compile`, GNU/Linux AArch64 executables.
- `ld-linux-aarch64.so.1` and `lib/` with the GNU/Linux dependency closure,
  including `libc.so.6`, `libreims_vgpu.so`, `libvulkan.so.1`, and
  `libvulkan_virtio.so`. Copy the real files under their runtime names, not symlinks.
- `reims-graphics.bundle/` with `Info.plist`, `reims-graphics`, `wire-version-3`,
  and `_CodeSignature/CodeResources` if present.

The packager generates the sole ICD manifest, records the payload's hashes, and
keeps the existing rootfs and package size limits. Omitting the input builds the
baseline CPU package. Existing data disks and import metadata do not change.

## Standalone Venus Probe

In the iDroidmony host, the Settings switch is off by default. When enabled for
the next launch, the host needs Metal 4 and the bundled KosmicKrisp framework.
Missing prerequisites or a failed host Metal round trip keep CPU mode. A
successful round trip tests Metal import of host memory, not Vulkan external
memory import, the Venus capset, or a guest-completed draw.

In a separate iPhoneOS device harness, boot an authored Linux test image with
the matching Venus ICD and Vulkan loader. Run `idroid-venus-probe` with that
ICD as the only `VK_DRIVER_FILES` entry; the probe does not need Reims or
Apple firmware. It rejects CPU and non-Venus devices, dispatches a compute
shader, and requires all 4,096 result bytes to match after a bounded Vulkan
fence wait. Keep the existing CPU path if the probe fails. A pass proves outer
Linux-to-host compute only; it does not exercise iOS guest Metal or desktop
composition. Cross-compilation and shader validation do not run this test on
a device.

If `scripts/firmware/idroid_venus_probe.comp` changes, regenerate the words of
`ProbeShader` in `scripts/firmware/idroid_venus_probe.c` with glslang 16.7.0:

```sh
glslang -V --target-env vulkan1.0 -Os -g0 --spirv-val --vn ProbeShader \
  -o probe-shader.h scripts/firmware/idroid_venus_probe.comp
```

## Device Acceptance

On an iOS device, the GPU service must report a ready device before `ikernel`
attempts the optional handshake. `optional GPU host attached` in the Linux
console confirms handshake success, not Metal rendering. Missing or
nonresponsive services take the CPU path. With a compatible service, open the wallpaper/lock-screen preview
and check that `SBRendererService` submits and completes Metal work without
the software-renderer assertion. Compare with the CPU package on the same
device, guest data, and memory settings. Test that the desktop remains visible
if `gpu-host` cannot initialize. Do not use this headless mode to claim GPU
desktop composition, faster scrolling, or zero-copy presentation.
