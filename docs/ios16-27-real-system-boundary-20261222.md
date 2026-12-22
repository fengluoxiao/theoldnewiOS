# iOS16–27 real-system boundary

The project has two separate acceptance layers:

1. **Generic AArch64 VM acceptance**: an iOS27 host embeds the AArch64 QEMU
   core, obtains JIT readiness through StikJIT when needed, loads an ELF64 ROM,
   enters the guest, emits semihost output, and exits cleanly. The current
   branch is implementing this layer.
2. **Real Apple iOS acceptance**: the guest loads a matching DarwinBoot,
   Apple kernelcache, ADT/device tree, ramdisk, trust cache, Data/OS/SystemOS,
   and reaches launchd/SpringBoard for each iOS16–27 profile.

The second layer cannot be claimed from the current inputs. The repository
does not contain a verified Apple kernelcache/trust-cache set for iOS16–27, and
the task boundary forbids bypassing secure boot, AMFI or protected firmware
keys. A public IPSW download or a QEMU binary alone is not equivalent to a
bootable iOS system.

The current workflow therefore stops at the generic VM/dylib proof. It does
not package an IPA that pretends to boot iOS16–27. An IPA becomes a valid
delivery only after the iOS27 host run records guest start/exit and the real
system inputs are lawfully available for a selected profile. Until then, the
correct artifacts are the AArch64 dylib candidate, ROM, and explicit failure
or readiness logs.
