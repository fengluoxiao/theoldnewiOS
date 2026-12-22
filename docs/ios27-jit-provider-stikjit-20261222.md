# iOS27 JIT provider boundary: StikJIT / StikDebug

## Finding

StikJIT and StikDebug can be used as the **host-side JIT acquisition provider**
for an iOS 17.4+ application that has `get-task-allow`. They do not provide an
ARM64 guest CPU, a virtual SoC, an XNU boot path, or a way to execute an Apple
kernel inside an iOS application. They therefore fit the iOS16–27 full-system
project only at the AArch64 translator layer.

The pinned public source snapshots inspected on 2026-12-22 are:

- StikJIT: `a9ccad90c7a8cb547f77ff338890e6633a65ac43`
- StikDebug: `a70698fb4d720c8dfcbe98b444e28ebfb8fe2b36`

The source copies are preserved under
`D:/OldNewiOS/outputs/firmware-research/stikjit/`.

StikJIT is MPL-2.0 and StikDebug is AGPL-3.0. The host can depend on the
StikJIT framework without copying StikDebug's app UI, but distribution must
still preserve the applicable notices and source obligations. The project
should not vendor either project blindly into the public IPA.

## QEMU trap compatibility

The pinned QEMU source uses the older brk #0x69 trap in tcg/region.c. The
inspected StikJIT universal.js deliberately rejects that trap and requires the
universal calls (x16=1, brk #0xf00d for preparation and x16=0, brk #0xf00d for
detach). The AArch64 build now applies
scripts/firmware/patch_qemu_stikjit_universal.py after verifying the exact
QEMU commit and records before/after hashes in the build evidence. The patch is
idempotent and refuses a fuzzy source match. It changes the JIT trap adapter
only; it does not attach a debugger or prove that JIT ran.

## What the provider supplies

StikJIT handles pairing-file input, RSD tunnel setup, Developer Disk Image
preparation/mounting, debugger attachment, and the bundled universal or legacy
JIT script. StikDebug is the user-facing debugger/JIT enabler and can launch
the target process through its URL protocol. The upstream integration guide
requires all of the following before a target can be marked JIT-ready:

1. iOS 17.4 or later on the host device.
2. `get-task-allow` on the process that will receive JIT.
3. A readable pairing file.
4. A selected script when TXM/SPTM is present; the universal breakpoint
   protocol uses `brk #0xf00d`, with `x16 == 0` for detach and `x16 == 1` for
   region preparation.
5. All executable regions prepared before the debugger detaches.

The built-in framework is designed for a separate helper process/extension
because a process cannot safely attach a debugger to itself. This is a host
integration constraint, not a guest-CPU feature.

## How it fits the full-system route

The full-system route remains layered:

```text
iOS27 host app
  ├─ StikJIT helper (pairing/RSD/DDI/debugger/JIT readiness)
  ├─ AArch64 guest translator (JIT only after readiness)
  ├─ virtual SoC: RAM, GIC, timer, UART, storage, display/input devices
  └─ guest boot: ROM → DarwinBoot → XNU EL1 → launchd → SpringBoard
```

StikJIT can make the translator's executable pages available on a development
device. It cannot make the host app load protected iOS firmware, bypass
AMFI/secure boot, supply Apple keys or trust caches, or turn a standalone
`qemu-system-aarch64` executable into an embedded iOS VM. The existing M0
standalone target therefore still needs a separate embedded AArch64 entry and
an authored ROM execution proof before any XNU work begins.

## Integration decision

The project should expose a developer-only JIT provider interface with these
states:

`unavailable → preparing → ready → running → failed`

The provider must report the actual failure stage (pairing, tunnel, DDI
download, DDI mount, debugger attach, script, or region preparation). A URL
launch or a successful DDI download is not JIT readiness. The guest VM must not
start until the provider reports `ready`; if a later executable region is
needed after detach, the provider must reconnect and prepare it instead of
silently executing an unblessed page.

The first implementation target is an iOS27 Simulator/device host contract and
an optional StikJIT helper integration. The old ARM32 no-JIT compatibility
path stays independent. No StikJIT binary is copied into the public app until
the helper target, signing, deployment gate, and license obligations are
explicitly satisfied.

## Evidence boundary

This report is source/API research. It is not evidence that JIT was enabled on
the user's device, that the AArch64 guest executed, or that iOS16–27 booted.
Those require an iOS27 Xcode build and an actual device/simulator run.
