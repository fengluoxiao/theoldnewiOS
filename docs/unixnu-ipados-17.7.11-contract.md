# UniXNU iPadOS 17.7.11 input contract

This is an audit contract for the selected `iPad7,1 / 21H461` profile. It is
not a boot image format and it does not turn an Apple IPSW into a runnable
system. The checker is intentionally separate from the generic format-2
importer because format 2 only describes UEFI, variables, ESP, OS and
SystemOS; it cannot represent the DarwinBoot hand-off or the writable Data
seed.

Run the Windows-native structural audit with:

```powershell
python scripts/firmware/unixnu_guest_contract.py D:\prepared-ipados-17.7.11 `
  --profile-toml D:\UniXNU\profiles\os\ipados-17.7.11-21H461\profile.toml `
  --output D:\OldNewiOS\outputs\unixnu-17.7.11-audit.json
```

The selected directory must contain `unixnu-guest.json`. Its `files` object
has exactly these typed roles:

```json
{
  "uefi": "uefi.fd",
  "variables": "variables.fd",
  "esp": "esp",
  "kernelcache": "kernelcache",
  "adt": "kernelcache.adt",
  "darwinBoot": "DarwinBoot.efi",
  "trustCache": "static.trustcache",
  "systemTrustCache": "system.trustcache",
  "rootPolicy": "root-policy.bundle",
  "data": "data.dbr",
  "os": "OS.dmg",
  "systemOS": "SystemOS.dmg"
}
```

The manifest must bind those files to the exact profile and declare
`secureBoot`, Apple signature verification, and AMFI as enabled. Its
`security.rootAuthorization` must be exactly
`Apple BootROM/iBoot and Apple-signed boot manifest`; an owner-generated key
or owner root policy does not preserve Apple's boot authorization. It must
have an empty `textFixups` list. Post-validation executable-page rewriting is
not a permitted substitute for a signature-valid boot chain.

`staticReady=true` means only that all declared files, paths and optional
digests passed local checks. The report always keeps `guestBootVerified=false`.
It also keeps `appleBootAuthorizationVerified=false`: a manifest field is not
cryptographic proof that Apple authenticated the boot manifest or root policy.
That proof and the actual guest run are still required.
Independent evidence is still required for the iOS 27 host, DarwinBoot handoff,
XNU/`launchd`, SpringBoard visibility, and a guest touch round-trip. The
checker never downloads Apple keys, decrypts AEA content, modifies code pages,
or claims that a generic QEMU `virt` board is an iPad.

When `--profile-toml` is supplied, the profile identity is checked as well and
the audit rejects any non-empty `[payload].text_fixups`. The pinned public
17.7.11 profile currently declares four such entries, so it is intentionally
rejected until a no-fixup build proves that the system reaches the same
userland without post-validation executable changes.

The public UniXNU QEMU recipe is useful as a reference for these roles, but it
replaces board firmware and adds a source-built platform kernel/owner policy.
The pinned `qemu_root_defconfig` states that APFS cannot authenticate its root
without Apple's boot manifest; it accepts the OS volume with repository-owner
policy instead. Even when block checks and AMFI/CoreTrust remain active, this
changes the root authorization principal and does not meet this contract.
That route is not proof of an unchanged retail Apple boot chain. A package
cannot be offered as a bootable OldNewFirmware IPA until an iOS 27 native run
provides the evidence list above.
