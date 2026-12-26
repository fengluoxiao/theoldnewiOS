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
  Metal 4 and memory conditions. It is not an iOS XR launcher.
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

Kernarium's device runtime also requires the app process to have an actually
granted Increased Memory Limit entitlement. The runtime reads the signed
process's live capability. Adding its plist key or having an upstream Andarium
framework that was signed under some other developer's provisioning profile
does not grant the OldNewiOS app this capability. The current firmware app's
build path has not been granted or tested with it.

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
