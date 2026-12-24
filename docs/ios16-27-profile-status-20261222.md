# iOS/iPadOS 17/26/27 profile status

The table lists the UniXNU profiles and related firmware catalog entries for
the full-system route:

| profile | product/build | architecture | kernel/XNU input | status in OldNewFirmware |
| --- | --- | --- | --- | --- |
| `ios-17.7-21H16` | `iPhone15,2` / `21H16` | arm64e | XNU 10063 family | cataloged with Range components; no OldNewFirmware App boot proof |
| `ipados-17.7.11-21H461` | `iPad7,1 / j120ap` / `21H461` | arm64 | XNU `10063.141.1` | no pinned QEMU device model for this board; the available UniXNU profile has text fixups/owner-root policy and is rejected; no OldNewFirmware App boot proof |
| `ios-27.0.1-24A446` | `iPhone17,3` / `24A446` | arm64e | vphone600/cloudOS 26.4 pairing plus XNU `12377.121.6` | guest IPSW cataloged; cloudOS merge, AEA decrypt and launch proof still missing |
| `ipados-26.5.2-23F84` | `iPad16,1 / J410AP` / `23F84` | arm64e | XNU `12377.121.6` | app can select/download IPSW members by Range; no AEA decrypt, format-2 generation or launch proof |
| `ipados-27.0.1-24A446` | `iPad16,1 / J410AP` / `24A446` | arm64e | XNU `12377.121.6` plus 27-specific patch/fileset rules | app can select/download IPSW members by Range; no AEA decrypt, format-2 generation or launch proof |

The 17.7.11 workflow consumes a matching Apple kernelcache, closed Apple
prelink roots, ADT, static/System trust caches, DarwinBoot payload and OS /
SystemOS images. The 26.5.2 and 27.0.1 profiles describe analogous inputs,
but the current phone-side format-2 importer does not produce those inputs from
an IPSW. A downloaded or decompressed IPSW therefore stays an inspected source
archive and must not be marked bootable.

The listed 26/27 profiles are useful implementation targets, not runtime
evidence. A valid claim requires matching board-specific boot inputs and
device support, cryptographically authenticated Apple authorization where the
guest uses Apple's secure boot chain, an iOS 27 host build and QEMU run, and
evidence that the guest reaches `launchd` and `SpringBoard`. A profile
manifest or downloaded IPSW alone cannot meet these boundaries. In particular,
the listed j120ap guest has no authenticated launch path or matching device
model in this app today.

The firmware app catalog records Apple CDN URLs and profile-specific component
keys, including `KernelCache`, `DeviceTree`, `StaticTrustCache`,
`Cryptex1,SystemTrustCache`, `OS`, and `Cryptex1,SystemOS`. Modern entries use
HTTP Range requests to inspect the
ZIP64 directory, select the exact `Customer Erase Install (IPSW)` identity, and
fetch only the listed ZIP members in resumable, SHA-256 marked 32 MiB pieces
with two connections. Legacy iPhoneOS 3–9 downloads keep the existing full-IPSW
background transfer path. Neither path marks a downloaded archive or component
set bootable; modern AEA decryption and format-2 preparation remain separate.

On 2026-12-22 the Apple CDN range endpoints were read without downloading the
whole IPSW. The ZIP64 directory and compressed `BuildManifest.plist` identified
iPadOS 17.7.11 `iPad7,1 / j120ap / 21H461` (6,835,124,840 bytes), iPadOS 26.5.2
`iPad17,3 / j820ap / 23F84` (10,444,728,265 bytes), and iPadOS 27.0.1
`iPad17,3 / j820ap / 24A446` (11,654,176,243 bytes). All three had one
`Customer Erase Install (IPSW)` identity for the selected board containing the
six requested component keys. The 26/27 manifests also had a second `Recovery
Customer Install` identity for that board; the app filter explicitly excludes
it so recovery-only members cannot be mistaken for the full OS input set.
The range probe proves only CDN ZIP/manifest access and identity matching, not
that all multi-gigabyte members have been downloaded or decrypted.

The first bytes of the selected volume members were also checked through the
same range path. In 17.7.11, `OS` is a plain stored DMG and
`Cryptex1,SystemOS` is a deflated plain DMG. Both volumes for the two
`iPad17,3 / j820ap` archives begin with `AEA1` and carry `com.apple.wkms.url`
and WKMS authentication metadata. The WKMS observation applies to those two
archives only. The app stages AEA members as encrypted inputs; it does not
have an authenticated restore path that makes those volumes usable by the
guest.

## Device identity correction — 2026-12-24

A cross-check against the live IPSW metadata found that earlier rows for
`iPad17,3` were mislabeled as “iPad (A16)” and used the `J820AP` M5 iPad Pro
board. The vPhone Windows README instead records one iPad mini running
iPadOS 27.0.1. That product is `iPad16,1 / J410AP`; both the 26.5.2 and
27.0.1 catalog entries now use the matching Apple CDN URL, archive size, and
SHA-256 for that exact product. Likewise, `iPhone17,3` is iPhone 16, not
iPhone 16 Pro. These are catalog corrections, not guest-boot evidence.

Sources: [iPad16,1 IPSW metadata](https://api.ipsw.me/v4/device/iPad16,1?type=ipsw),
[iPhone17,3 IPSW metadata](https://api.ipsw.me/v4/device/iPhone17,3?type=ipsw), and the
[pinned vPhone Windows guest report](https://github.com/atomsprout/vphone-windows/blob/3fc44aa9c62afcc709e011132341764f94cf5439/vphone-linux/README.md#L72).

On 2026-12-24, Apple CDN range reads verified each ZIP64 directory and the
size and CRC of its `BuildManifest.plist`. Each manifest had exactly one
`Customer Erase Install (IPSW)` identity matching the product, build, and
board below. The counts show cataloged ZIP members found, not full downloads.

| Product / board / build | Cataloged archive size (bytes) | Cataloged members found | `OS` begins with `AEA1` | `Cryptex1,SystemOS` begins with `AEA1` |
| --- | ---: | ---: | --- | --- |
| `iPad7,1 / j120ap / 21H461` | 6,835,124,840 | 17/17 | No | No |
| `iPad16,1 / J410AP / 23F84` | 10,649,108,246 | 6/6 | Yes | Yes |
| `iPad16,1 / J410AP / 24A446` | 11,759,417,454 | 6/6 | Yes | Yes |
| `iPhone17,3 / D47AP / 24A446` | 12,343,857,610 | 22/22 | Yes | Yes |

This probe did not verify whole-file SHA-256, WKMS metadata for the corrected
catalog entries, Apple restore authorization, or guest startup. The target
`iPad7,1 / j120ap / 21H461` still has no authenticated boot path in
OldNewFirmware and no SpringBoard or guest touch result.

Source: UniXNU commit `62815157e9bd44a910fa8c727ad0f631d834796f`,
`profiles/os/*/profile.toml`, inspected 2026-12-22.
