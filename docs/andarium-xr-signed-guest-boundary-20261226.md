# Andarium is not an XR iOS boot backend

> **Superseded target (2026-12-26):** The user has explicitly changed the
> acceptance target to the iDroid-style iOS userspace route and waived guest
> signature checking and Apple boot authorization. Do not gate this route on
> iBoot, an Apple-personalized restore ticket, trust-cache membership, or stock
> guest code signatures. The pinned iDroid policy parses signature metadata
> but does not authenticate certificate chains, CMS blobs, IM4M tickets or
> executable content. Keep ZIP CRC, pinned SHA-384 member hashes, AEA HMAC,
> APFS structure, dependency commit/patch hashes and host IPA codesign as
> integrity or packaging checks; none is represented as Apple signature
> verification. The current target is one OldNewiOS IPA on iOS 27, with
> generic Kernarium Linux hosting `ikernel` and iOS 18.7.13 userspace. Android
> is not part of this path. The signed full XR-system route documented below is
> historical and remains separate.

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
- A bounded public-release range inspection did confirm that
  `Andarium-1.3-20.ipa` (`asset 882419178`, 1,274,099,672 bytes) contains the
  iPhoneOS ARM64 framework member for `KRuntime_Android_6_18_4K` and exports
  `_kernarium_runtime_get_api_v28`, which the pinned source resolves by name.
  Its corresponding loader, API header and loader header match the OldNewiOS
  source pin byte-for-byte and declare API 65. The framework-member SHA-256 is
  `d7625db2afc6b17fa4de529632701908d5e77e50f8b06665c0a808696f258068`; only
  15,032,643 asset bytes were range-read and CRC checked, never a full IPA.
  This proves symbol compatibility only. It did not call the symbol or start
  Android. The receipt is at
  [andarium-1.3-r39-export-v28.json](D:/OldNewiOS/outputs/firmware-research/andarium-1.3-r39-export-v28.json).
- The production factory also checks for a live Increased Memory Limit
  entitlement. OldNewiOS's reviewed host entitlement file now requests that
  capability and Extended Virtual Addressing alongside `get-task-allow`, and
  the packager verifies the exact signed set. The build receipt records
  `provisioning_profile_authorization_verified=false` and
  `live_device_grant_verified=false`; requesting a plist capability does not prove
  the signing profile includes it or that the installed device process receives
  it, so device startup has not been established.
- The pinned Kernarium
  [`LICENSES/README.md`](https://github.com/imxieyi/Kernarium/blob/68f954512524ad797966eaffb8b9eb6517384f74/LICENSES/README.md#L3)
  says its runtime links a GPL-2.0-only Linux kernel into the same binary.
  OldNewiOS's [license](https://github.com/fengluoxiao/theoldnewiOS/blob/7f99d0f/LICENSE)
  matches the standard [MPL 2.0 text](https://www.mozilla.org/MPL/2.0/index.txt).
  The [Mozilla FAQ](https://www.mozilla.org/en-US/MPL/2.0/FAQ/) explains that
  Exhibit B in the full license text does not by itself attach the opt-out
  notice to the source. No separate OldNewiOS opt-out notice was identified in
  the reviewed tree. Before distribution, review the actual source and license
  provenance of each combined component and payload, confirm MPL §3.3 and GPL
  obligations for the resulting work, and provide matching source, build
  scripts and notices. No license was changed and the review does not certify
  the whole combined app for distribution.

The iDroid XR fork is a useful target-specific research reference: its source
selects `iPhone11,8 / n841ap / 18.7.13 / 22H401`. It replaces XNU with
`ikernel` and starts userspace directly. Firmware preparation modifies the
installed shared dyld cache and registers launchd jobs. Its
[`kernel/codesign.cpp`](https://github.com/pnutowo/iDroid-ios18/blob/b534aa4ff51ad004a20562465ad694f84eb6ae03/kernel/codesign.cpp#L1-L5)
states signatures are parsed for metadata but not verified. No path was found
that checks executable content against the XR's original trust caches.
Embedding iDroid inside Andarium would add nested Android process and graphics
boundaries and still would not restore Apple iBoot-to-XNU verification.

The newer-looking [VirtualPhone](https://github.com/flyingsquirrel0419/VirtualPhone)
targets iPhone 11/T8030 and iOS 14.x; its roadmap does not verify physical
SpringBoard, and it needs a modified guest. [SansiOS](https://github.com/jeffda67/SansiOS)
reports iOS 14.0b5 end-to-end, an iOS 16.6.1 restore hang, an iOS 18.0 restore
failure, experimental iOS 18.5, and stripped AMFI. Neither meets 22H401's
trust requirement. Apple's published
[Virtualization](https://developer.apple.com/documentation/virtualization)
and [Hypervisor](https://developer.apple.com/documentation/hypervisor) APIs
list macOS as host; no documented vendor-supported local iOS-host XR restore
route was found.

The 2026-12-26 follow-up checked nearby current projects by the features they
actually publish. [LiveSimBooter](https://github.com/khanhduytran0/LiveSimBooter/blob/d68e361010b2c833e489607c79ac9aba5638df12/README.md)
reports SpringBoard on an iPhone 18 Pro running iOS 27, but starts a fixed
iOS 26 Simulator guest that shares the host kernel; it does not boot an XR
IPSW. The current [vphone-cli](https://github.com/Lakr233/vphone-cli/blob/d18ba0bbaed60fbc3d85997d1c916837378e0c63/README.md)
documents an Apple Silicon Mac host, so its boot chain cannot be embedded as
an on-device iOS 27 runtime by the published path. [Corellium's REST API](https://support.corellium.com/sdk/apis/rest/)
documents cloud and appliance targets; its reviewed release notes mention
18.7.12, not XR build 22H401. The newly checked [S5LBox](https://github.com/j0shua-SYSON/S5LBox)
at commit `2638c7b7cb4f441fbe258340d953b9da334f19c4` is the closest public
example of a full classic iPhone OS guest in an iOS app. Its [architecture](https://github.com/j0shua-SYSON/S5LBox/blob/2638c7b7cb4f441fbe258340d953b9da334f19c4/docs/ARCHITECTURE.md)
emulates an iPhone 3G S5L8900/ARMv6 machine and interprets the guest CPU on
iOS. Its [boot-chain notes](https://github.com/j0shua-SYSON/S5LBox/blob/2638c7b7cb4f441fbe258340d953b9da334f19c4/docs/BOOT_CHAIN.md)
say SecureROM is not modeled, iBoot is not run, and the synthetic handoff
enters XNU directly. IMG3 SHSH/CERT presence is recorded without RSA
verification; the checked 3.1.3 kernel is patched. “No JIT or jailbreak” in
its README refers to the host iOS device, not preservation of the guest's
Apple secure-boot checks. Its portable interpreter and host display/input
adapters are architectural references only; this ARMv6/IMG3 route cannot boot
A12/ARM64 XR build 22H401. [ClassicTouch](https://github.com/Yuki-1018/ClassicTouch)
also targets legacy 32-bit hardware through iOS 10.3.4, and [Bootbox](https://github.com/yu314-coder/Bootbox)
documents QEMU-Wasm Linux and Android guests. None publishes the required local
XR/22H401 Apple-rooted boot path. These checks narrow available integration
routes; they do not prove that no private or future backend exists.

A follow-up review of [Henge's pinned restore path](https://github.com/Leviidev/Henge/blob/86c81d05745541f23ee6d1bc8c253d2c689aa5ba/host/install.c#L1-L8)
shows that standard Apple TSS personalization can serve a generated ECID for
its supported `VirtualMac2,1` guest. Public [idevicerestore](https://github.com/libimobiledevice/idevicerestore/blob/1e04e19a4d3832cfadd3aaaefdba1531fa212b27/src/idevicerestore.c#L2498-L2550)
and [libtatsu](https://github.com/libimobiledevice/libtatsu/blob/master/src/tss.c#L420-L452)
code also requires the matching AP nonce and, when supplied, SEP nonce plus
the selected restore identity. That makes a standard XR TSS request a
plausible, separate experiment while 22H401 is signed; no such request or
ticket was made here. Even a returned AP IMG4 ticket would authorize only its
bound components/ECID/nonces. It would not supply the XR SecureROM or a
matching SEP execution environment, so this ticket experiment is not an
XR boot route or a SpringBoard/touch milestone.

OldNewiOS's prepared-input contract accordingly leaves
`appleBootAuthorizationVerified=false` and `guestBootVerified=false` until an
actual authorized boot is independently observed.

## Host verification results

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
The next revision passed the live simulator record to readiness and failure
diagnostics, with a regression test for both paths.

The corrected [Xcode 27.1 run `51913045790`](https://github.com/fengluoxiao/theoldnewiOS/actions/runs/51913045790)
passed 55 source contracts, the sanitized synthetic IPSW range harness, the
iPhoneOS host compile/link, and the iOS 27.2 iPhone 18 Pro Simulator fixture.
The actual Simulator test app launched; an independently decoded `simctl`
screenshot showed red before input and green after the fixture called the
adapter's `touchSlot` directly. Both pixel oracles verified 253,575 of 253,575
pixels. Lifecycle callbacks were ordered
through storage sync, stop, and worker return; cancellation, concurrent-start
exclusion, isolated data, and refusal to restart after an unclean stop also
passed. Artifact `17899250076` was verified as SHA-256
`ff2b5072134ae89d9fe5d2276f923dc058f1150d064326ebef5ebe91deddeb5e` under
`D:/OldNewiOS/outputs/firmware-research/andarium-xcode27-51913045790`.

The receipt is explicit that this was the production adapter against a
development-authored loader and Metal renderer, not Andarium, Android, Apple
firmware, a physical device, or an IPA. The test-app ad-hoc signing is
Simulator-only evidence and does not test the live memory entitlement or a
phone signing profile.

The AArch64 two-vCPU IRQ fixture is a separate generic-QEMU check. It assembles
and links as ELF64/AArch64 on Windows, but the archived J120-only QEMU executable
does not implement generic `virt` and rejected it before loading the ELF. A
read-only review found that the existing Xcode 27 iOS Simulator QEMU host can
run a guest variant with SMP, GICv2 and a separate IRQ oracle. Such a result
would establish generic `virt` CPU/interrupt operation. This check covers
neither XR hardware, Andarium, Apple trust nor iOS boot.

No new IPA is produced by these checks. The outstanding architectural work is
to locate a documented Apple-authorized boot provider that supports the exact
`iPhone11,8 / n841ap / 22H401` guest on an iOS 27 app host, or to use an
independently supported runtime for that precise boot chain. Until then, retain
the launch gate; don't turn Android frames, IPSW metadata or a compiled IPA into
an XR guest-success claim.

### Android-free XR userspace route

For a userspace target, the intended architecture is one iOS 27 host app
containing the Kernarium runtime, its generic Linux environment, and an
`ikernel`-style provider for the Darwin process interface. The pinned
[Kernarium architecture](https://github.com/imxieyi/Kernarium/blob/68f954512524ad797966eaffb8b9eb6517384f74/README.md#L27-L44)
and [runtime interface](https://github.com/imxieyi/Kernarium/blob/68f954512524ad797966eaffb8b9eb6517384f74/Kernarium/Runtime/KernariumRuntime.h#L38-L45)
separate the Linux guest from the Android guest. The
[iDroid XR fork](https://github.com/pnutowo/iDroid-ios18/blob/b534aa4ff51ad004a20562465ad694f84eb6ae03/README.md#L70-L86)
uses Linux processes and supplies Darwin services in userspace. That
architecture does not need Android or an emulated T8020 board. It also does
not execute XR iBoot or XNU; the user has waived those checks for this route.

The existing [Andarium adapter](../firmware/ios/AndariumRuntime.mm) selects
Android for native validation; it does not enter this product route. The new
[Linux adapter](../firmware/ios/KernariumLinuxRuntime.mm) selects the generic
Linux flavor and supplies only a rootfs directory and writable overlay. Format
4 routes the product launcher to this adapter, and the optional
`include_ios_userspace` workflow builds the pinned framework into that IPA.
That connection has not yet been validated on an iOS 27 device.
The [Simulator result](https://github.com/fengluoxiao/theoldnewiOS/actions/runs/51913045790)
used an authored loader and frames, not a Linux kernel or iOS userspace.
The XR fork does not enforce guest executable signatures. That is accepted for
the current route, not represented as Apple signature verification. Its pinned
[`kernel/codesign.cpp`](https://github.com/pnutowo/iDroid-ios18/blob/b534aa4ff51ad004a20562465ad694f84eb6ae03/kernel/codesign.cpp#L3-L5)
states that signature metadata is parsed for `csops` and `Nothing is verified`;
[`tools/fwprep/registry.go`](https://github.com/pnutowo/iDroid-ios18/blob/b534aa4ff51ad004a20562465ad694f84eb6ae03/tools/fwprep/registry.go#L229-L234)
records that this environment does not enforce the secure-boot chain. The
OldNewiOS receipts therefore set `guest_signature_verification=false` and
`apple_boot_authorization_required=false`. Existing Apple-chain receipts keep
`appleBootAuthorizationVerified=false`; the userspace receipts record the
skipped policy rather than turning it into a verified pass.

The engineering sequence is to start the actual generic Linux runtime on
iOS 27, prove a Linux init executes, place the pinned static `ikernel` and the
prepared XR iOS root in that Linux filesystem, then enter the original
`/sbin/launchd` through `ikernel`. Linux-init output is only substrate
evidence. iOS userspace startup requires evidence that `ikernel` mapped the XR
dyld shared cache and `/sbin/launchd`, entered it, and launched a system
service. SpringBoard and visible touch response remain the final acceptance.
No stage after the source adapter has yet been validated on iOS 27.

### Headless stock XR boot route

The separately delivered [main-account test IPA](https://github.com/fengluoxiao/theoldnewiOS/actions/runs/51925705417)
contains the firmware import and version-label fixes at `ba43756`.
Its checked build receipt has `aarch64_backend.embedded: false` and
`guest_boot_tested: false`. Including the optional AArch64 engine would add the
`virt` and `vresearch101` machines, not an XR (`n841ap`, A12/T8020) machine.
The pinned fork's [T8030 machine](https://github.com/YahiaAngelo/qemu-vphone/blob/9b73f1542ce55f7e14e933efb3cdd7079621731d/hw/arm/apple-silicon/t8030.c#L3923)
is an iPhone 11/A13 machine. The exact XR route in `ModernFirmwareBackend.inc`
continues to refuse launch before QEMU CPU entry.

GPU bring-up is not a prerequisite for the first XR milestone. The pinned
[research machine](https://github.com/YahiaAngelo/qemu-vphone/blob/9b73f1542ce55f7e14e933efb3cdd7079621731d/hw/vmapple/vresearch101.c#L1439)
has a PL011 UART separately attached to its serial backend; the upstream
[T8030 board](https://github.com/YahiaAngelo/qemu-vphone/blob/9b73f1542ce55f7e14e933efb3cdd7079621731d/hw/arm/apple-silicon/t8030.c#L3726)
uses Apple UART with QEMU's character-device interface. The iOS wrapper
already tolerates the absence of a display. Normal QEMU serial character
devices can carry a supported board's console without GPU. No matching XR
board or authorized XR boot runtime was found, so changing the graphics or
serial flags cannot yield that guest's boot evidence today.

For the historical signed headless milestone, require observed Apple boot
authorization, execution of the matching stock XR kernel, root mount, and PID 1
`launchd` on the requested iOS 27 host, with executable verification still
enforced. That requirement applies only to the historical stock route and
does not apply to the accepted format-4 Kernarium Linux userspace route above.
iDroid's Linux process log and the authored QEMU console do not meet the
historical signed check. Desktop and touch remain later milestones. No new
guest boot or IPA was attempted for this headless audit.
