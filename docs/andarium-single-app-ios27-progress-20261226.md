# App-local Andarium and iPhone XR iOS 18.7.13

The active target is a single OldNewiOS app, with no separately installed
Andarium app. Its runtime and guest would need to operate on an iOS 27 device;
final acceptance requires the actual iPhone XR iOS 18.7.13 system desktop and
a real touch delivered into that guest, with Apple's guest trust preserved.

## Implemented host-side pieces

- `GuestRuntimeBackend.h` now optionally describes a native UIKit view and its
  measured size. The existing QEMU BGRX frame-copy backend keeps its original
  path. The host never counts mounting a view as a boot milestone.
- `AndariumRuntime.mm` is an Android-only prototype around pinned upstream
  Kernarium loader API 28. It selects Android normal mode, disables Android
  AOT activation and root mode, blocks unused cameras, keeps data writable
  under the application-support directory, and checks the runtime's measured
  Metal 4 and memory conditions. Its 4 GiB Android allocation follows the
  iDroid fork's experimental XR substrate floor; the 32 GiB userdata setting
  follows its documented fresh-install storage requirement. These reserve a
  host budget but do not authenticate or start any XR iOS binary. It is not an
  iOS XR launcher.
- `andarium_embed.py` verifies the r39 release manifest, exact iPhoneOS/ARM64
  framework Mach-O dependency closure, independent input hashes and GPL source
  notices before it stages bundle-relative frameworks and the four immutable
  Android normal-boot files. Android user data is separate. A release's
  optional root material is excluded.
- An Xcode 27 iPhoneOS link-only workflow and a development host source are
  isolated from the normal product IPA workflow. No Android screen or iPhone XR
  screen is produced or signed by them.

## Independent gates that remain closed

The iDroid iOS 18 fork targets the exact XR `iPhone11,8 / n841ap / 18.7.13 /
22H401`, but its documented image preparation changes the shared dyld cache and
launchd jobs. Its execution code explicitly says that code-signature checks
are not verified. That fork cannot meet the requested original-byte Apple
trust condition. Android booting or Android touch input would be a separate
runtime milestone and cannot count as iOS SpringBoard.

This worktree's XR iOS guest admission remains closed. Apple's published
device boot and update authorization bind restore measurements to the device;
no documented Apple-authorized virtual restore/boot platform has been found
for this XR/A12/build. The local firmware catalog and package preparation do
not produce that authorization.

A source-pinned review used bounded HTTP ranges (not full IPA downloads) on
public Andarium 1.3 and 1.4 release assets. The 1.3 archive has the r39
Android 17 user manifest, the pinned ARM64 4 KiB Android kernel, the four
normal-mode immutable payload files and the five expected iOS 27 ARM64
frameworks. Its 1.10 GB sparse system disk is bound by the original release
layout. The root accessory and Magisk APK are present upstream but excluded by
this normal-Android boot request. The 1.4 release is a newer Android 17/r44
host distribution, not an iOS guest, and would require pinning its newer loader
API and source together. The archive member names and direct app-bundle paths
match the staging helper. This checks archive identity and layout; no system
disk or framework body was fetched by that audit.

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

The opened public workflow `andarium-host-check.yml` failed in its first
link-check run, with no successful compile evidence or failure log available
through the current unauthenticated worker session. The next check records its
compiler output in the public run summary. Even a successful link-only run
would not build/install an IPA, prove the capability is granted, boot Android,
or satisfy the XR desktop/touch target.

## Evidence boundary

Windows source contracts and parser checks are local logic evidence only.
There is no verified device framework or installed Android release in the
worktree, no Xcode or attached iOS device on this Windows host, and no signed
native launch result. No IPA has been built or delivered for this goal.
