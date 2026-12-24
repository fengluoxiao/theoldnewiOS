# Modern Apple boot-chain admission

`scripts/firmware/apple_boot_chain_contract.py` is the admission boundary for
the selected `iPad7,1 / iPadOS 17.7.11 / 21H461` guest. It is intentionally
separate from the old ARM32 preparer and from the five-file format-2 importer.

The input manifest must bind all of these roles to their exact SHA-256 bytes:

`BuildManifest`, the Apple boot manifest, `DarwinBoot`, kernelcache, ADT,
static and System trust caches, root policy, writable Data, OS, SystemOS, and
an external Apple-root verification receipt. Its security fields must retain
secure boot, Apple signature verification and AMFI, name the Apple
BootROM/iBoot root, and contain no text fixups or repository-owner root policy.

The contract validates paths, identity, file digests and the provenance shape.
It does not implement Image4/CMS verification and never treats a JSON boolean
as cryptographic proof. The `externalAppleRootVerificationReceiptClaimPresent`
field means only that the input contains a receipt file and a matching digest;
it does not authenticate that receipt or its verifier. This contract always
reports `launchAllowed=false` and
`appleBootAuthorizationVerified=false`. The current iOS app has no platform
verifier and rejects the modern QEMU launch even when all manifest-supplied
hashes are internally consistent.

A future authorized verifier may admit an internal launch only after it
cryptographically validates genuine Apple authorization for this exact board
and boot chain. That is a pre-launch requirement, separate from release
acceptance: only an independent iOS 27 run that proves the DarwinBoot handoff,
XNU/launchd, visible SpringBoard and guest touch may report guest boot
verified or produce a deliverable IPA. A ticket-shaped file or an internal
admission result must not imply those post-launch facts.

Until a platform verifier authenticates the Apple receipt and the boot app
consumes that verified result, the host must not turn a download receipt into
a QEMU launch command. Owner-root policies, patched code pages, AMFI weakening,
and self-authored trust receipts are rejected.

## Public provider check — 2026-12-24

[Apple's release notes](https://support.apple.com/en-us/127112) list iPadOS
17.7.11 for the physical 12.9-inch iPad Pro (2nd generation). The firmware
catalog selects `iPad7,1 / j120ap / 21H461`. Apple's
[boot documentation](https://support.apple.com/guide/security/boot-process-for-ipad-and-iphone-devices-secb3000f149/web)
describes stage-by-stage signature verification, and its
[update authorization documentation](https://support.apple.com/guide/security/secure-software-updates-secf683e0b36/web)
describes binding the personalized response to the device's ECID and an
anti-replay value. An Apple CDN download supplies firmware bytes, not
personalization for a guest device. Apple's documented
[restore procedure](https://support.apple.com/en-us/108925) connects a physical
iPad to a computer.

| Candidate | What its public documentation or demo covers | Missing evidence for this target |
| --- | --- | --- |
| Apple [Virtualization](https://developer.apple.com/documentation/virtualization) / [Hypervisor](https://developer.apple.com/documentation/hypervisor) | Apple's public API metadata lists macOS as the host platform for both; Virtualization documents macOS and Linux guests. | No public iOS-host API for restoring or booting this iPad guest. |
| [StikDebug](https://github.com/StikDebug/StikDebug) + QEMU | Host app JIT for eligible debug builds. QEMU describes [`virt`](https://www.qemu.org/docs/master/system/arm/virt.html) as a generic virtual Arm platform. | JIT does not supply the `j120ap` device model or Apple boot authorization. A synthetic guest execution test verifies neither. |
| [iDroid v0.12.0](https://github.com/tiann/iDroid/tree/v0.12.0#how-it-works) | Runs iOS/iPadOS userspace on Android with `ikernel` and Linux process/syscall support. Its iPad test target is iPad mini 6 with iPadOS 27.2.1. | A different host and guest, with an alternate kernel rather than the original Apple boot chain. |
| [Henge](https://github.com/Leviidev/Henge/blob/86c81d05745541f23ee6d1bc8c253d2c689aa5ba/docs/architecture.md) / [vPhone](https://github.com/Lakr233/vphone-cli) | Henge documents a JIT virtual Mac on iOS and a Mac restore personalized by Apple for a virtual Mac ECID; vPhone documents iOS guests on an Apple Silicon Mac. | Neither documents this iPad guest and Apple-rooted boot on an iOS 27 host. Henge's Mac personalization is a useful research lead, not evidence that Apple authorizes a virtual `j120ap`. |
| [Purplish](https://github.com/olliemunday/Purplish) | Publishes examples of older iPhone firmware running on iPhone, including iOS 6.1.3. | No documented `iPad7,1 / 21H461` run or verification against this contract. |

No reviewed provider demonstrated SpringBoard and a guest touch for the
selected build on iOS 27 with the Apple-rooted guest boot chain intact. This
is a finding about reviewed public routes, not a proof that emulation is
impossible. To reconsider it, require a documented virtual restore or boot
provider for this board with authentic Apple authorization, followed by actual
host evidence of the selected build reaching SpringBoard and responding to a
touch. A CRC-checked component receipt and an IPA built by Xcode do not meet
either requirement.

Henge's implementation gives its virtual Mac a persistent random ECID and
passes it through its standard UniversalMac restore implementation before
Apple personalization. This is a concrete architecture reference; it does not
show that an iPad `j120ap` ticket with its board/chip identity is issued or
accepted by the corresponding boot chain. Henge
[issue #113](https://github.com/Leviidev/Henge/issues/113) reports one TSS
request timeout while restoring a Mac guest from an iPad Pro host. That is an
unresolved request failure, not evidence of Apple rejecting the ECID or of an
iPad guest being tested.

The repository's pinned `modern_aarch64_qemu` is
[`YahiaAngelo/qemu-vphone`](https://github.com/YahiaAngelo/qemu-vphone/tree/9b73f1542ce55f7e14e933efb3cdd7079621731d),
with `machine=vresearch101`, `cpu_model=apple-gxf`, and the vphone600/CloudOS
boot-chain inputs. Its source identifies `vresearch101` as an Apple research
VM, describes the ECID as a `VZMacMachineIdentifier`, and provides AVPBooter
DFU USB. The catalog pairs its iPadOS 27.0.1 profile with CloudOS 26.4. Those
facts do not make it the `j120ap` iPadOS 17.7.11 machine. The app's format-3 validator now binds the pinned `iPhone17,3 / D47AP` and
`iPad16,1 / J410AP` products to the 27.0.1 build and paired CloudOS profile.
IPSW metadata identifies `iPad17,3 / J820AP` as an M5 iPad Pro, not the iPad
mini used in the vPhone Windows report. The validator rejects
`iPad7,1 / j120ap / 17.7.11 / 21H461` before examining boot receipts. This is a
target-matching guard, not a boot implementation or Apple authorization proof.
