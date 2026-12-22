# iPadOS 17/26/27 profile status

UniXNU currently publishes three OS profile directories that are relevant to
the full-system route:

| profile | product/build | architecture | kernel/XNU input | status in OldNewFirmware |
| --- | --- | --- | --- | --- |
| `ipados-17.7.11-21H461` | `iPad7,1` / `21H461` | arm64 | XNU `10063.141.1` | upstream QEMU recipe exists; no OldNewFirmware App boot proof |
| `ipados-26.5.2-23F84` | `iPad17,3` / `23F84` | arm64e | XNU `12377.121.6` | profile only; no App input generation or launch proof |
| `ipados-27.0.1-24A446` | `iPad17,3` / `24A446` | arm64e | XNU `12377.121.6` plus 27-specific patch/fileset rules | profile only; no App input generation or launch proof |

The 17.7.11 workflow consumes a matching Apple kernelcache, closed Apple
prelink roots, ADT, static/System trust caches, DarwinBoot payload and OS /
SystemOS images. The 26.5.2 and 27.0.1 profiles describe analogous inputs,
but the current phone-side format-2 importer does not produce those inputs from
an IPSW. A downloaded or decompressed IPSW therefore stays an inspected source
archive and must not be marked bootable.

The listed 26/27 profiles are useful implementation targets, not runtime
evidence. A valid claim for each profile still requires a matching generated
format-2 directory, an iOS 27 host build, a QEMU run, and evidence that the
guest reaches `launchd` and `SpringBoard`.

The firmware app catalog now exposes the Apple CDN URLs for all three profiles
and records the UniXNU component plan (`KernelCache`, `DeviceTree`, both trust
cache members, `OS`, and `SystemOS`) beside each entry. The current background
transfer still preserves the complete IPSW archive; the component list is used
to drive preparation and prevents the UI from treating a downloaded archive as
a bootable image. Range-only member extraction remains a separate preparation
step because the OS/SystemOS members can be multi-gigabyte AEA/DMG payloads.

Source: UniXNU commit `62815157e9bd44a910fa8c727ad0f631d834796f`,
`profiles/os/*/profile.toml`, inspected 2026-12-22.
