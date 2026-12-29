# App-local Andarium and iPhone XR iOS 18.7.13

The active target is a single OldNewiOS app, with no separately installed
Andarium app. Its runtime and guest would need to operate on an iOS 27 device;
final acceptance requires the actual iPhone XR iOS 18.7.13 system desktop and
a real touch delivered into that guest. For this route the user explicitly
waived Apple boot authorization and guest signature verification, matching
iDroid's metadata-only behavior. This is a skipped check, not a verified pass.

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
  optional root material is excluded. The pinned Kernarium runtime includes a
  GPL-2.0-only Linux kernel. OldNewiOS's top-level [LICENSE](../LICENSE)
  matches the standard [Mozilla MPL 2.0 license text](https://www.mozilla.org/MPL/2.0/index.txt);
  the Exhibit B section inside the full template is not itself the separate
  opt-out notice. Mozilla's [FAQ](https://www.mozilla.org/en-US/MPL/2.0/FAQ/)
  explains this distinction. No source-level MPL opt-out notice was identified
  in the reviewed OldNewiOS tree. The exact combined-source and payload
  provenance, MPL §3.3 / GPL obligations, and corresponding source/build-script
  distribution still require review before publishing a runtime-containing
  application. No repository license has been changed.
- An Xcode 27 iPhoneOS link-only workflow and a development host source are
  isolated from the normal product IPA workflow. No Android screen or iPhone XR
  screen is produced or signed by them. The workflow stages the two QEMU API
  headers and the miniz headers from the same pins as the existing firmware
  builder, then supplies the corresponding include directory and miniz flags.
  The header preparation passed on Windows with the real upstream inputs.

## Independent gates that remain closed

The current format-4 Kernarium Linux userspace route is not gated on guest
signatures, trust caches, an IM4M ticket or Apple boot authorization. The
paragraphs below explain why the historical full-system and signed routes
remain closed; they do not reopen those checks for format 4. The remaining
acceptance gates are actual Linux-guest execution, `ikernel` mapping and
entering the prepared iOS userspace, PID 1/system-service startup, SpringBoard
and visible touch response.

The iDroid iOS 18 fork targets the exact XR `iPhone11,8 / n841ap / 18.7.13 /
22H401`, but its documented image preparation changes the shared dyld cache and
launchd jobs. Its execution code explicitly says that code-signature checks
are not verified. That behavior is accepted for the current route;
`guest_signature_verification=false` and
`apple_boot_authorization_required=false` are recorded in the build receipts.
Android booting or Android touch input would be a separate runtime milestone
and cannot count as iOS SpringBoard.

The existing firmware download catalog previously omitted this exact XR build,
so an official local IPSW could not pass the app's catalog-bound component
staging route. The catalog now has the Apple CDN URL, 8,683,862,315-byte size
and public-feed digest for `iPhone11,8 / n841ap / 18.7.13 / 22H401`. A bounded
range review against Apple's own BuildManifest read 145,707 bytes and found one
`n841ap` Customer Erase identity, with all selected roles present. This enables
the normal on-device download or local-archive staging flow; it does not change
the QEMU admission gate or turn a staged component receipt into a boot package.
The metadata digest comes from `api.ipsw.me`; the whole 8.68 GB IPSW was not
downloaded or rehashed in this review.

The extracted `BuildManifest.plist` itself was bounded-read from the same Apple
CDN IPSW, ZIP-CRC checked, and pinned at 272,385 bytes with SHA-256
`04781857cb64b59ea685e3cacb7bc24e70591185f5fedf3ff92615e4883294fc`. Eleven
complete member ranges were also inflated or read and matched against their
48-byte BuildManifest SHA-384 values, including both volume seals, both trust
caches, DeviceTree, LLB/iBSS, and AOP/AVE. This is sample validation, not a
claim that all 8.34 GB of planned component bodies were read in this review.
The native staging paths now check the pinned manifest digest and each
component's full member digest, in addition to the ZIP CRC.

That statement needed one important AEA1 correction. A direct read of Apple's
22H401 `094-32062-048.dmg.aea` (`1,677,721,600` bytes) produced ZIP CRC32
`0x4b422c68` (matching the ZIP directory) but raw-container SHA-384
`dc61c08f26d974deb33b044caa3e0f206b3c28abfcf44796d78d4936491e3102717548cb77938224aa0ce99ce48c40e0`,
which does not equal the `f88a1e6d...71cbb` BuildManifest `Digest`. The
BuildManifest value is therefore not the SHA-384 of the encrypted AEA1 file.
iDroid's `FirmwareDownload.java` likewise verifies the IPSW member with ZIP
CRC/size only, then its AEA decoder verifies segment HMAC/SHA-256 and root
header HMAC. The staging code now does the same: AEA1 members are checked for
exact ZIP size and CRC32 while plain members retain their BuildManifest
SHA-1/SHA-256/SHA-384/SHA-512 checks. The manifest Digest remains in the
receipt as metadata for the later authenticated AEA/payload stage.

The preparation page also falls back to `components/BuildManifest.plist` when
an earlier component attempt failed before creating `extracted/`, and the
validated manifest is copied into `extracted/` immediately after identity
validation. Verification failures now preserve cancellation and I/O errors
instead of relabeling them as CRC/Digest corruption, so `.zip-part` and
`.resume.json` survive a pause or read failure; only confirmed corrupt data is
discarded. Error messages name the Apple component and member.

The component recheck had a concrete iOS-arm64 performance defect: it allocated
a 1 MiB buffer but `read()` used `sizeof(buffer)`, which is the 8-byte pointer
size on the target. Verifying the planned 8.34 GB could therefore issue about
1.04 billion read calls. It now requests up to 1 MiB, rejects short/truncated
files and in-place mutation, and checks cancellation during and after each
component. Cached member reuse and both Apple-CDN/local-archive repair paths
apply the same rule: plain members also require the BuildManifest Digest,
while AEA1 members require exact ZIP size/CRC. A corrupt member gets one
bounded re-fetch and then a concrete integrity error rather than a retry loop.

Manual rechecks are owned by a cancelable page-scoped token. Leaving or
reloading the preparation page cancels the read loop and invalidates queued
progress/completion updates; normal download and extraction ownership remains
in the background task manager. Older records only offer source routes that
actually exist, newer unsupported receipt revisions remain non-actionable, and
the preparation card distinguishes local IPSW recovery from Apple CDN access.
The then-current source contracts passed; those early logs predate the later
simulator wrapper correction and are retained here as historical results.

The pinned host adapter now has a separate Xcode 27 iOS Simulator fixture that
compiles a dev-authored loader into a test-only app and exercises actual Metal
frames, touch handoff, stop ordering, data-directory isolation and relaunch
refusal. The production iPhone factory remains simulator-restricted, and the
fixture has no Andarium binaries or Apple firmware. Its runner result is
Run `51913045790` later passed the adapter fixture in an iOS 27.2 iPhone 18 Pro
Simulator. Its explicitly authored frames and direct adapter-method touch call
prove only that test surface, never Android or the XR guest.

The home screen and launch argument planner now share an explicit modern-route
classifier, so the stock XR profile and other closed profiles cannot use the
generic `virt` argument path after their cards are disabled.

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
granted Increased Memory Limit capability. Linux/iDroid packages now request
6144 MiB by default, matching iDroid's documented 6 GiB minimum; this is a
guest-RAM request, not a claim that 6 GiB of physical RAM is available.
Extended Virtual Addressing widens addressability, not physical memory. The
runtime reads the signed process's live capabilities and separately budgets
GPU memory from the same host process limit, guest RAM, engine use, and
headroom. Kernarium's pinned upstream behavior warns when the GPU budget falls
below its 352 MiB safety floor and still attempts the launch; the Linux/iDroid
adapter follows that iDroid-parity behavior rather than adding a second refusal.
The reviewed OldNewiOS entitlements now request both capabilities alongside
`get-task-allow`, and the build validates that the exact three-key set is
present on the signed host executable. That requests the capabilities; it does
not grant them. The receipt therefore records
`provisioning_profile_authorization_verified=false` and
`live_device_grant_verified=false`. A framework signed under another developer's
profile, an embedded plist request, or a successful compile/link is not
authorization evidence.

The public Andarium 1.3 and 1.4 IPAs both have code-resource seals and neither
has an embedded provisioning profile. Their archives therefore do not let us
establish whether the released process had Increased Memory Limit. This result
does not establish that OldNewiOS can obtain it from its ordinary signing
profile. The runtime's live entitlement check will still refuse to start if
the system did not grant the capability. Recheck the exact provisioned signing
profile and live entitlement on an authorized device before accepting userspace
startup; a plist request or successful compile/link alone is insufficient.

The [public check](https://github.com/fengluoxiao/theoldnewiOS/actions/runs/51888584229)
and the second-account check `51890154463`
both ended before receiving an `xcode-27` runner. The private check has no
executed steps; GitHub annotated it with “The job was not acquired by Runner
of type hosted even after multiple attempts.” The workflow publishes a
compiler transcript when its steps do run. A successful link-only run would
still not build/install an IPA, prove the capability is granted, boot Android,
or satisfy the XR desktop/touch target.

Public run `51893143546` and private run `51893601299` for `ae95a2e` were both
cancelled after repeated hosted-runner acquisition attempts, before any
workflow step. Their annotations report unavailable hosted runners; neither is
source-build evidence.

The public runner acquired and compiled the corrected main host source on
commit `5ec0fb9`. Its separate Andarium harness link failed because that
compile-only command omitted `CoreGraphics`, leaving the expected CGRect and
CGSize symbols unresolved. Commit `e6026be` links CoreGraphics explicitly; its
public [Xcode 27.1 host check](https://github.com/fengluoxiao/theoldnewiOS/actions/runs/51895667398)
passed the 27 source contracts, compiled the product `main.m` translation unit
and linked the native Andarium validation harness. This is compile/link
evidence only. The private-account copy of that run did not receive a runner.

The device transcript from public IPA `675b1a7` showed the native `MTKView`
attached to the window with a measured `246x533` guest rectangle, but reported
`contentScaleFactor=inf`. The host treated a finite positive scale as a startup
prerequisite, so `nativeDisplayViewDidLayout:` was never called and the
Kernarium worker never started. The fix normalizes invalid content/layer scale
values from the window screen or a safe `1.0` fallback, and activates the
native surface using the mounted window and non-empty bounds instead. This
explains the empty Linux console and the settings page's "guest not running"
state; it was not a 6144 MiB admission failure.

The next device transcript on `1ee47c4` confirmed that display activation was
fixed: `activate=1`, `raw-scale=inf`, `effective-scale=3.00`, and the
Kernarium worker entered with 6144 MiB admitted. Linux 6.18 booted through
block devices, DRM, networking, and the EROFS root mount. PID 1 then exited
with `kernarium compact init: cannot mount devtmpfs`, causing the kernel panic
reported in the crash IPS. The kernel had already auto-mounted devtmpfs at
`/dev`, so the second mount returned `EBUSY`. The compact init now accepts an
existing devtmpfs mount after confirming `/dev/null` exists and still fails
for every other mount error.

The device transcript on `960cad9` reached compact PID 1 with the EROFS root
and kernel-mounted devtmpfs already working. The next failure was
`ext4: Unknown parameter 'noatime'`: the init passed `"noatime"` as ext4 mount
data, but `noatime` is the VFS `MS_NOATIME` flag (`1024`), not an ext4 option.
The init now passes `MS_NOSUID | MS_NODEV | MS_NOATIME` in the flags argument
with no mount-data string. This is a Kernarium-guest adaptation, not an iDroid
parity claim: iDroid runs on Android and passes an already mounted root
directory to `ikernel`, while the Linux guest must mount its framework-provided
ext4 data image itself.

The first acquired compile caught actual host source errors: QEMU's legacy and
AArch64 headers declared conflicting pause/resume names; the modern backend
referenced an AArch64 guest milestone callback that its pinned bridge header
does not define; and an IPSW receipt validator called `IPSWRangeSHA256` before
its definition. The pause/resume prototypes now receive AArch64-local aliases,
the unwired milestone placeholder was removed, and the hash helper is forward
declared. The rerun must compile the host translation unit before these changes
can be called verified.

All exact-XR catalog, trust-pin, integrity, preparation-UI and route-classifier
changes after the successful `e6026be` check still need a fresh Xcode 27 compile.
The added CI job now also compiles and runs the synthetic IPSW range contract
under address/undefined-behavior sanitizers, then runs the authored host adapter
in an actual iOS 27 Simulator. Neither native result has run for this source
revision yet.

Commit `0b527a1` acquired Xcode 27.1. Its 53 Python source contracts and
sanitized harness fixture generation passed. Product `main.m` and the existing
iPhoneOS device-host link both compiled. The native range harness then caught
an Objective-C local-staging call that referenced the component digest just
before its declaration. The digest is now parsed and rejected on invalid input
before the fetch call, and the duplicate post-fetch whole-file read was removed
because the fetch helper already validates that cache/new file before return.
The source contract now pins this declaration-before-use order. The previous
run is a build failure, not device, simulator, or XR evidence. A fresh Xcode
27 run is needed to continue into the range harness and iOS 27 Simulator
fixture.

The [next Xcode 27.1 run](https://github.com/fengluoxiao/theoldnewiOS/actions/runs/51909377376)
on `5f337cd` passed 54 source contracts, the sanitized native synthetic IPSW
harness (including component verification, cache repair, and local archive
staging), and the iPhoneOS compile and link checks. Its Simulator SDK did not
declare `MTLGPUFamilyMetal4`, so the authored fixture stopped at compilation
before creating or launching a simulator. The adapter now compiles the
production factory's Metal 4, bundle and entitlement checks only for iOS
devices. The Simulator production factory still refuses to start, and the
separate authored fixture still has to show the two frames and input. The
verified diagnostic archive is artifact `17896642524`, SHA-256
`8298eef0711cf5cecf56a6eeb489ee98a4f6ff7003cb5e6e036587348db53cf2`.

Xcode 27 run `51910220414` then passed the adapter contracts, sanitized
synthetic IPSW harness, iPhoneOS host compile/link, Simulator source compile,
test-app ad-hoc signature check, and actual Simulator boot/readiness. The
fixture stopped before app installation because its wrapper passed an empty
report to `graphics_check.wait_until_responsive()`, which expects a `simulator`
record; failure collection hit the same missing key and masked the first
error. Its diagnostic artifact is `17897834012`, SHA-256
`56288b3b49dbcd4a2f7f7bbe0e9c7ea134ab77d1b4c7dff1e937b6bb5a656b3f`. The
wrapper now passes its live simulator record to readiness and centralizes
failure collection so diagnostics cannot hide the originating error. A
regression test checks that failure states retain the simulator identity,
first error and any screenshots already captured.

Xcode 27 run `51913045790` passed the adapter contracts and sanitized range
harness, compiled and linked the iPhoneOS host, and ran the adapter fixture in
an actual iOS 27.2 Simulator. The first independently decoded screenshot had
253,575/253,575 pixels red; after the fixture called the adapter's `touchSlot`
directly, the next screenshot had 253,575/253,575 pixels green. This proves
that test adapter's explicit method call changed its development-authored
frame; it does not test the product UIKit touch-routing path. The run also
passed lifecycle, cancellation, instance-exclusion, storage-isolation
and stop checks. Artifact `17899250076` is verified as
`ff2b5072134ae89d9fe5d2276f923dc058f1150d064326ebef5ebe91deddeb5e` under
`D:/OldNewiOS/outputs/firmware-research/andarium-xcode27-51913045790`. The
artifact receipt explicitly records no Andarium binary, Android guest, Apple
firmware, physical-device test or IPA.

## Evidence boundary

Windows source contracts and parser checks are local logic evidence only.
There is no verified device framework or installed Android release in the
worktree, no Xcode or attached iOS device on this Windows host, and no signed
native launch result from Windows. Later Xcode 27 builds and delivered IPAs
are recorded separately and do not replace a live-device launch transcript.

The later iPhone XR transcript and Linux console logs on build `616c210`
reached the compact init after EROFS, devtmpfs, and the framework-provided
ext4 data mount had all succeeded. Upload then failed with guest status `6`:
the host had put each component's Apple BuildManifest `Digest` into KFPROV01.
That value is the raw file SHA-384 for the plain DeviceTree input, but it is
not the raw container SHA-384 for either `.aea`; iDroid likewise leaves AEA
container integrity to the AEA decoder's segment HMAC and SHA-256 checks.
The compact protocol now keeps the three pinned BuildManifest digests for
metadata validation, sends a separate one-pass raw-file SHA-384 for each
transfer, and rejects both a reused AEA manifest digest and a payload that
does not match the transfer digest. DeviceTree still requires the pinned
digest, and AEA authentication remains delegated to the decoder. Firmware
signature verification remains skipped at iDroid parity. This source change
still needs an Xcode 27 build and a fresh device transcript; the existing
`OldNewFirmware-616c210.ipa` is evidence for the preceding failure, not this
fix.
