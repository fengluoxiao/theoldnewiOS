# Andarium is not an XR iOS boot backend

The requested product combines Andarium in one OldNewiOS app with an Apple-
trusted iPhone XR guest running iOS 18.7.13 / 22H401. Andarium only boots an
Android/Linux guest. Its API accepts Android runtime, release and data-disk
inputs; it has no IPSW/iBoot/SEP restore or iOS-kernel boot interface. Integrating
that runtime cannot make the XR guest appear.

## What current checks establish

- The Apple CDN IPSW selected in the app is the 8,683,862,315-byte
  `iPhone11,8_18.7.13_22H401_Restore.ipsw`. On 2026-12-26 the public
  [ipsw.me device feed](https://api.ipsw.me/v4/device/iPhone11,8?type=ipsw)
  reported `signed: true` for build 22H401. That is current provider metadata,
  not a personalized restore ticket or a cryptographic authorization receipt
  for a virtual machine.
- Apple documents [device boot](https://support.apple.com/guide/security/boot-process-for-ipad-and-iphone-devices-secb3000f149/web)
  and [personalized software updates](https://support.apple.com/guide/security/secure-software-updates-secf683e0b36/web).
  An IPSW being available and described as signed does not provide the virtual
  device's Apple authorization or implement the XR's A12 board and boot path.
- Apple’s public [Hypervisor](https://developer.apple.com/documentation/hypervisor)
  and [Virtualization](https://developer.apple.com/documentation/virtualization)
  documentation lists macOS as the supported host. It does not document an
  iOS-host service for virtualizing an iPhone restore.
- The public Kernarium 68f954512524ad797966eaffb8b9eb6517384f74
  [Andarium build instructions](https://github.com/imxieyi/Kernarium/blob/68f954512524ad797966eaffb8b9eb6517384f74/Andarium/README.md#build)
  build iOS framework slices that run Android. Its
  [`andarium-simulator-vulkan` test](https://github.com/imxieyi/Kernarium/blob/68f954512524ad797966eaffb8b9eb6517384f74/tests/integration/android/run_andarium_simulator_vulkan.py)
  boots Android in an iOS Simulator and verifies Venus/lavapipe frames, not
  Apple iOS firmware or host-routed screen touches.
- Inputs for that upstream real-Android simulator lane are missing locally:
  its accepted r39 system image is about 1.10 GB and its AOT archive about
  154 MB. There is no standalone published Andarium framework package; the
  pinned framework must be built from source on Xcode 27. The simulator lane
  is therefore a possible Android integration milestone, but it cannot advance
  the XR Apple-boot acceptance and would still need an adapter touch test.
- The production factory also checks for a live Increased Memory Limit
  entitlement. OldNewiOS's current app entitlement file does not contain that
  capability. Adding a plist field alone would not grant it, so device Android
  startup has not been established.

The iDroid XR fork is not a safe substitute for this acceptance condition: its
published preparation changes the shared dyld cache and launchd jobs, and its
runner documentation says code-signature checks are not verified. OldNewiOS's
prepared-input contract accordingly leaves
`appleBootAuthorizationVerified=false` and `guestBootVerified=false` until an
actual authorized boot is independently observed.

## Work in progress

Commit `ec01ac4` keeps the Metal 4 device check out of the Simulator-only build
because the iOS Simulator SDK does not declare the physical-device family
constant. It leaves that check in the iPhoneOS build and leaves the Simulator
factory fail-closed. Xcode 27 run `51910220414` passed the adapter contracts,
sanitized synthetic IPSW harness, iPhoneOS host compile/link, Simulator source
compile, test-app ad-hoc signature check, and actual Simulator boot/readiness.
The fixture stopped before installation because the wrapper passed an empty
report to `graphics_check.wait_until_responsive()`, which expects a
`simulator` record; failure collection hit the same missing key and masked the
first error. The verified diagnostic artifact is `17897834012`, SHA-256
`56288b3b49dbcd4a2f7f7bbe0e9c7ea134ab77d1b4c7dff1e937b6bb5a656b3f`.
The wrapper now passes the live simulator record to readiness and failure
diagnostics, with a regression test for both paths. The corrected app still
needs to run its authored frames and touch sequence.

The AArch64 two-vCPU IRQ fixture is a separate generic-QEMU check. It assembles
and links as ELF64/AArch64 on Windows, but the archived J120-only QEMU executable
does not implement generic `virt` and rejected it before loading the ELF. A
read-only review found that the existing Xcode 27 iOS Simulator QEMU host can
run a new guest variant with SMP, GICv2 and a separate IRQ oracle. That would
prove only generic `virt` CPU/interrupt operation, not XR hardware, Andarium,
Apple trust or iOS boot; adaptation has not begun.

No new IPA is produced by these checks. The outstanding architectural work is
to locate a documented Apple-authorized boot provider that supports the exact
`iPhone11,8 / n841ap / 22H401` guest on an iOS 27 app host, or to use an
independently supported runtime for that precise boot chain. Until then, retain
the launch gate; don't turn Android frames, IPSW metadata or a compiled IPA into
an XR guest-success claim.
