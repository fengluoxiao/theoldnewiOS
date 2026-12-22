# iOS27 AArch64 embedded entry plan

The standalone QEMU build is still a CLI target. The next embedded target must
replace only the system/main.c link object with the iOS entry/UI glue while
retaining the same AArch64 archive closure. The relink plan emitted by the
workflow records that exact object and link command.

The first executable relink tool is
scripts/firmware/aarch64_ios_embed.py. It consumes an already cross-configured
iOS AArch64 QEMU build, compiles the iOS glue and host bridge with the same
compile flags, replaces system/main.c in the real link command, and rejects a
macOS-platform Mach-O after linking.

The device-side cross-build entry is
scripts/firmware/aarch64_ios_device_build.py. It selects the iPhoneOS27 SDK,
the minimal AArch64 virt machine, and the JIT TCG backend. Its output is still
only a dylib candidate until the authored ROM runs inside an iOS27 host app.

The host-side sequence is:

1. The iOS host obtains JIT readiness from StikJIT/StikDebug when the selected
   translator uses JIT. A failure remains in the provider state and prevents
   guest startup.
2. The host loads the authored ELF64 AArch64 ROM through
   onios_aarch64_host_load_elf, validates its executable entry and RAM bounds,
   then calls onios_aarch64_host_prepare.
3. The embedded QEMU entry calls qemu_init with a per-launch AArch64 machine
   and ROM argument set. After the machine reset state is established, it
   calls onios_aarch64_host_guest_started(host, entry) and emits the
   host-ready callback.
4. qemu_main_loop owns the VM thread. Semihost output and guest exit are
   routed through the independent AArch64 state/log schema; ARM32 iPod fields
   are not reused.
5. On loop termination, the entry calls onios_aarch64_host_guest_exit with
   the guest status before QEMU cleanup. A failed reset or exception calls
   onios_aarch64_host_fail instead.

The first iOS27 Simulator proof should run the authored ROM with virt and
semihosting. It must produce a simulator dylib and an installed app run before
the project begins adapting DarwinBoot, ADT, ramdisk, or XNU inputs. A
standalone macOS QEMU run is useful M0 evidence, but it does not satisfy the
iOS27 host requirement.

This document is an implementation boundary, not a claim that the embedded
dylib or complete iOS system already boots.
