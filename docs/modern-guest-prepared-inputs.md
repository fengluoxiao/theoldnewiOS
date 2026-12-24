# Prepared AArch64 guest input bundle (format 2)

This is the retained source contract for `ONFModernCreateGuestPackage` in
`firmware/ios/ModernGuestPackage.inc`. The helper assembles and validates files
that have already been prepared. It does **not** create UEFI firmware, an EFI
system partition, an OS disk, or a SystemOS disk from an IPSW. The shipping app
no longer includes or exposes that incomplete helper. Downloading or
extracting an IPSW is not preparation of these inputs.

The current device-preparation screen does not ask users to make or import this
bundle. It reports that automatic modern-system preparation is unavailable.
This file is an internal format contract only; following it does not make a
stock Apple iOS guest bootable.

The helper does not decrypt IPSW/AES/AEA content, obtain Apple keys, or bypass
Apple signature or trust checks. An AEA1 input is rejected. This format-2 QEMU
`virt` package contract is not proof that a stock Apple iOS guest can boot: a
successful package validation only records `inputsValidated=true` and
`guestBootVerified=false`. It must not be presented as a bootable iOS device
until a real guest launch has been observed independently.

## Directory layout

Select a directory containing a UTF-8 `guest-inputs.json` plus the five files
and directories it names. Paths are relative to the selected directory:

```text
prepared-guest/
  guest-inputs.json
  firmware.fd
  variables.fd
  esp/
    EFI/
      BOOT/
        BOOTAA64.EFI
  OS.dmg
  SystemOS.dmg
```

Template (`product`, `osVersion`, and `build` must match the selected IPSW
record exactly; replace the placeholders before use):

```json
{
  "schema": 1,
  "backend": "aarch64-qemu-virt",
  "name": "Prepared guest name",
  "product": "IPSW device identifier",
  "osVersion": "IPSW OS version",
  "build": "IPSW build identifier",
  "machine": "IPSW device identifier",
  "files": {
    "firmware": "firmware.fd",
    "variables": "variables.fd",
    "esp": "esp",
    "os": "OS.dmg",
    "systemOS": "SystemOS.dmg"
  },
  "vcpuCount": 4,
  "memoryMiB": 6144,
  "tbSizeMiB": 256,
  "display": {
    "width": 1376,
    "height": 1024,
    "maximumContacts": 10
  }
}
```

## Fields and checks

`schema` must be the integer `1`, and `backend` must be exactly
`aarch64-qemu-virt`. The source IPSW selection must provide a nonempty device,
version, and build. `product` must equal that selected device; `osVersion` and
`build` must equal the selected version and build; `machine` must equal
`product`. This identity match does not establish that the files came from or
are compatible with that IPSW.

`files` must contain exactly five keys: `firmware`, `variables`, `esp`, `os`,
and `systemOS`. Each value is a relative path of the expected type. Absolute
paths, `.`/`..` path components, commas, colons, and control characters are
rejected. Symlinks anywhere under the selected directory are rejected;
referenced component trees may contain only regular files and directories.
Both `firmware` and `variables` must be regular files between 1 and 64 MiB
and have equal lengths. The ESP directory must contain a regular
`EFI/BOOT/BOOTAA64.EFI` PE/COFF image with ARM64 (`AA64`) machine type and
PE32+ optional-header magic.

`os` and `systemOS` must be regular UDIF/DMG images with a `koly` trailer. An
image beginning with `AEA1` is rejected. This check validates container
markers; it does not authenticate the image or confirm it contains an Apple
system. The final firmware manifest is passed through the app's format-2
manifest validation before the staging directory is moved into the firmware
library.

Optional `vcpuCount` is an integer from 1 to 8. Optional `memoryMiB` is 2048 to
12288; `tbSizeMiB` is 64 to 1024. Optional display `width` and `height` are
320 to 4096; width must also be divisible by 16 and the four-byte framebuffer
must not exceed 64 MiB. `maximumContacts` is 1 to 10. Defaults are 4 vCPUs,
6144 MiB RAM, a 256 MiB translation cache, 1376x1024 display, and 10 contacts.

The packager checks free space for another copy of the inputs plus a reserve
of at least 512 MiB, copies into a temporary directory, writes
`firmware.json`, validates it, then moves the finished directory into the
firmware library. Assembly requests are serialized in the host app, and a
retry removes abandoned hidden `.format2-*` staging directories left by an
app termination during a previous copy. A normal validation or copy error
also removes its current staging directory. The result contains `firmware.fd`, `variables.fd`, `esp/`,
`OS.dmg`, `SystemOS.dmg`, and the generated `firmware.json`. The manifest marks
input validation only; it deliberately leaves guest boot unverified. The UI
reports that boundary and returns to the firmware library; it does not perform
a guest launch as part of assembly.

No sample payload is included here. Do not place copyrighted, encrypted, or
otherwise protected Apple firmware in this repository. Do not infer that a
directory matching this schema is an Apple-supported or runnable iOS image.

For the selected iPad7,1 / iPadOS 17.7.11 target, this five-file format is
rejected by the launcher. Use the separate
`scripts/firmware/apple_boot_chain_contract.py` admission instead. It requires
DarwinBoot, ADT, both trust caches, root policy, writable Data, the matching
BuildManifest and Apple boot manifest, plus an external Apple-root verification
receipt. A download receipt or owner-signed policy cannot be promoted to a
bootable image.
