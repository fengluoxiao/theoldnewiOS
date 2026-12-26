# App-local Andarium and iPhone XR iOS 18.7.13

The active target is a single OldNewiOS app, with no separately installed
Andarium app. Its runtime and guest would need to operate on an iOS 27 device;
final acceptance requires the actual iPhone XR iOS 18.7.13 system desktop and
a real touch delivered into that guest, with Apple's guest trust preserved.

## Implemented host-side pieces

- `GuestRuntimeBackend.h` now optionally describes a native UIKit view and its
  measured size. The existing QEMU BGRX frame-copy backend keeps its original
  path. The host never counts mounting a view as a boot milestone.
- `AndariumRuntime.mm` is an Android-only prototype around the pinned
  Kernarium loader (`kernarium_runtime_get_api_v28`, runtime ABI 65). It
  selects Android normal mode, disables Android
  AOT activation and root mode, blocks unused cameras, keeps data writable
  under the application-support directory, and checks the runtime's measured
  Metal 4 and memory conditions. Its 4 GiB Android allocation follows the
  iDroid fork's experimental XR substrate floor; the 32 GiB userdata setting
  follows its documented fresh-install storage requirement. These reserve a
  host budget but do not authenticate or start any XR iOS binary. It is not an
  iOS XR launcher.
- The native host now accepts another pause while a previous resume is queued.
  Pauses and resumes run in order; input stays closed while any accepted resume
  is outstanding. A local queue simulation reproduced the dropped pause on the
  prior version and passed late-completion and rapid-switch cases after the fix.
- `andarium_embed.py` verifies the r39 release manifest, exact iPhoneOS/ARM64
  framework Mach-O dependency closure, independent input hashes and GPL source
  notices before it stages bundle-relative frameworks and the four immutable
  Android normal-boot files. Android user data is separate. A release's
  optional root material is excluded.
- An Xcode 27 iPhoneOS link-only workflow and a development host source are
  isolated from the normal product IPA workflow. No Android screen or iPhone XR
  screen is produced or signed by them. The workflow stages the two QEMU API
  headers and the miniz headers from the same pins as the existing firmware
  builder, then supplies the corresponding include directory and miniz flags.
  The header preparation passed on Windows with the real upstream inputs.

## Independent gates that remain closed

The iDroid iOS 18 fork targets the exact XR `iPhone11,8 / n841ap / 18.7.13 /
22H401`, but its documented image preparation changes the shared dyld cache and
launchd jobs. Its execution code explicitly says that code-signature checks
are not verified. That fork cannot meet the requested original-byte Apple
trust condition. Android booting or Android touch input would be a separate
runtime milestone and cannot count as iOS SpringBoard.

The [pinned Kernarium architecture](https://github.com/imxieyi/Kernarium/blob/68f954512524ad797966eaffb8b9eb6517384f74/README.md)
links User-mode Linux as native code and emulates guest userspace instructions.
It does not present the XR's A12 board and hardware reset environment to iBoot.
JIT would speed some guest CPU execution and would not supply those missing
interfaces. Apple documents [Hypervisor](https://developer.apple.com/documentation/hypervisor)
and [Virtualization](https://developer.apple.com/documentation/virtualization)
for macOS hosts. [Corellium's published releases](https://support.corellium.com/releases)
mention the XR and iOS 18.7.12, with no published support located for 22H401;
its [API](https://support.corellium.com/sdk/apis/rest/) targets cloud or
appliance guests, not an embedded runtime on the host iPhone.

This worktree's XR iOS guest admission remains closed. Apple's published
device boot and update authorization bind restore measurements to the device;
no documented Apple-authorized virtual restore/boot platform has been found
for this XR/A12/build. The local firmware catalog and package preparation do
not produce that authorization.

A source-pinned review used bounded HTTP ranges (not full IPA downloads) on
public Andarium 1.3 and 1.4 release assets. A second review confirmed the 1.3
asset is still `Andarium-1.3-20.ipa` (asset ID `882419178`), not build 27.
The GitHub-reported whole-asset SHA-256 is
`d0dfe93f82909da7b3f108f9f07d0291e7c38641b8fa7be595ee626ca5663b0e`;
the review did not hash the whole asset independently. The 1.3 archive has the r39
Android 17 user manifest, the pinned ARM64 4 KiB Android kernel, the four
normal-mode immutable payload files and the five expected iOS 27 ARM64
frameworks. Its 1.10 GB sparse system disk is bound by the original release
layout. The root accessory and Magisk APK are present upstream but excluded by
this normal-Android boot request. The 1.4 release is a newer Android 17/r44
host distribution, not an iOS guest, and would require pinning its newer loader
API and source together. The archive member names and direct app-bundle paths
match the staging helper. The follow-up confirmed iPhoneOS ARM64 framework
metadata, and the included AOT header binds the release manifest and declared
system partition hash. It did not read the runtime's compiled export table
or independently verify the full system disk. The Android assets do not
provide XR firmware, so they were not bulk downloaded or staged.

Kernarium's device runtime also requires the app process to have an actually
granted Increased Memory Limit entitlement. The runtime reads the signed
process's live capability. Adding its plist key or having an upstream Andarium
framework that was signed under some other developer's provisioning profile
does not grant the OldNewiOS app this capability. The current firmware app's
build path has not been granted or tested with it.

The public Andarium 1.3 and 1.4 IPAs both have code-resource seals and neither
has an embedded provisioning profile. Their archives therefore do not let us
establish whether the released process had Increased Memory Limit. This result
does not establish that OldNewiOS can obtain it from its ordinary signing
profile. The runtime's live entitlement check will still refuse to start if
the system did not grant the capability.

The [public check](https://github.com/fengluoxiao/theoldnewiOS/actions/runs/51888584229)
and the second-account check `51890154463`
both ended before receiving an `xcode-27` runner. The private check has no
executed steps; GitHub annotated it with “The job was not acquired by Runner
of type hosted even after multiple attempts.” The workflow publishes a
compiler transcript when its steps do run. A successful link-only run would
still not build/install an IPA, prove the capability is granted, boot Android,
or satisfy the XR desktop/touch target.

The corrected source at `ae95a2e` also has not received an Xcode result yet.
Public run `51893143546` and private run `51893601299` were both cancelled
after repeated hosted-runner acquisition attempts, before any workflow step.
Their annotations report unavailable hosted runners; neither is source-build
evidence.

The public runner acquired and compiled the corrected main host source on
commit `5ec0fb9`. Its separate Andarium harness link failed because that
compile-only command omitted `CoreGraphics`, leaving the expected CGRect and
CGSize symbols unresolved. The workflow now links CoreGraphics explicitly.
The private-account run `51895373602` has not been inspected for a result.

The first acquired compile caught actual host source errors: QEMU's legacy and
AArch64 headers declared conflicting pause/resume names; the modern backend
referenced an AArch64 guest milestone callback that its pinned bridge header
does not define; and an IPSW receipt validator called `IPSWRangeSHA256` before
its definition. The pause/resume prototypes now receive AArch64-local aliases,
the unwired milestone placeholder was removed, and the hash helper is forward
declared. The rerun must compile the host translation unit before these changes
can be called verified.

## Evidence boundary

Windows source contracts and parser checks are local logic evidence only.
There is no verified device framework or installed Android release in the
worktree, no Xcode or attached iOS device on this Windows host, and no signed
native launch result. No IPA has been built or delivered for this goal.
