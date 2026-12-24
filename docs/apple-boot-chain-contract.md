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
it does not authenticate that receipt or the verifier. `launchAllowed` remains
`false` and `appleBootAuthorizationVerified` remains `false` until an
authorized platform-specific verifier cryptographically validates a real
receipt bound to this board and boot chain, and an independent iOS 27 run
proves the DarwinBoot handoff, XNU/launchd, SpringBoard and guest touch. The
current iOS app has no such verifier and rejects the modern QEMU launch even
when all manifest-supplied hashes are internally consistent.

Until this contract and the external verifier succeed, the host must not turn
the download receipt into a QEMU launch command. Owner-root policies, patched
code pages, AMFI weakening, and self-authored trust receipts are rejected.
