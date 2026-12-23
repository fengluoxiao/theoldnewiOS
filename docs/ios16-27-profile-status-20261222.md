# iOS/iPadOS 17/26/27 profile status

UniXNU currently publishes three OS profile directories that are relevant to
the full-system route:

| profile | product/build | architecture | kernel/XNU input | status in OldNewFirmware |
| --- | --- | --- | --- | --- |
| `ios-17.7-21H16` | `iPhone15,2` / `21H16` | arm64e | XNU 10063 family | cataloged with Range components; no OldNewFirmware App boot proof |
| `ipados-17.7.11-21H461` | `iPad7,1` / `21H461` | arm64 | XNU `10063.141.1` | upstream QEMU recipe exists; no OldNewFirmware App boot proof |
| `ios-27.0.1-24A446` | `iPhone17,3` / `24A446` | arm64e | vphone600/cloudOS 26.4 pairing plus XNU `12377.121.6` | guest IPSW cataloged; cloudOS merge, AEA decrypt and launch proof still missing |
| `ipados-26.5.2-23F84` | `iPad17,3` / `23F84` | arm64e | XNU `12377.121.6` | app can select/download IPSW members by Range; no AEA decrypt, format-2 generation or launch proof |
| `ipados-27.0.1-24A446` | `iPad17,3` / `24A446` | arm64e | XNU `12377.121.6` plus 27-specific patch/fileset rules | app can select/download IPSW members by Range; no AEA decrypt, format-2 generation or launch proof |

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

The firmware app catalog exposes the Apple CDN URLs for all three profiles
and records the exact UniXNU component keys (`KernelCache`, `DeviceTree`,
`StaticTrustCache`, `Cryptex1,SystemTrustCache`, `OS`, and
`Cryptex1,SystemOS`). Modern entries use HTTP Range requests to inspect the
ZIP64 directory, select the exact `Customer Erase Install (IPSW)` identity, and
fetch only the listed ZIP members in resumable, SHA-256 marked 32 MiB pieces
with two connections. Legacy iPhoneOS 3–9 downloads keep the existing full-IPSW
background transfer path. Neither path marks a downloaded archive or component
set bootable; modern AEA decryption and format-2 preparation remain separate.

On 2026-12-22 the Apple CDN range endpoints were read without downloading the
whole IPSW. The ZIP64 directory and compressed `BuildManifest.plist` identified
the expected products/builds: iPadOS 17.7.11 `iPad7,1 / 21H461` (6,835,124,840
bytes), iPadOS 26.5.2 `iPad17,3 / 23F84` (10,444,728,265 bytes), and iPadOS
27.0.1 `iPad17,3 / 24A446` (11,654,176,243 bytes). All three had one
`Customer Erase Install (IPSW)` identity for the selected board containing the
six requested component keys. The 26/27 manifests also had a second `Recovery
Customer Install` identity for that board; the app filter explicitly excludes
it so recovery-only members cannot be mistaken for the full OS input set.
The range probe proves only CDN ZIP/manifest access and identity matching, not
that all multi-gigabyte members have been downloaded or decrypted.

The first bytes of the selected volume members were also checked through the
same range path. In 17.7.11, `OS` is a plain stored DMG and
`Cryptex1,SystemOS` is a deflated plain DMG. In 26.5.2 and 27.0.1, both
volume members begin with `AEA1` and carry `com.apple.wkms.url` plus WKMS
authentication metadata. The App therefore saves those AEA members as
encrypted inputs and refuses to pass them to QEMU until a legal AEA key/decrypt
step produces a verified plain DMG. The current code deliberately does not
invent or log Apple keys.

Source: UniXNU commit `62815157e9bd44a910fa8c727ad0f631d834796f`,
`profiles/os/*/profile.toml`, inspected 2026-12-22.
