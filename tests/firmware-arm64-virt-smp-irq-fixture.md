# AArch64 `virt` SMP IRQ fixture

This developer-authored bare ELF targets only the generic QEMU `virt` machine:
two vCPUs, PSCI over HVC, GICv2, and the architected virtual timer. It needs no
OS image, firmware image, disk, or network. It is not an Apple board, an Apple
firmware test, or evidence about iOS XR boot.

It assembles and links as a freestanding AArch64 ELF with the same Clang/LLD
builder as `scripts/firmware/aarch64_guest_elf_contract.py`. Run the bounded
compile/ELF gate on Windows or macOS:

```pwsh
python -B scripts/firmware/aarch64_virt_smp_irq_check.py --compile-only `
  --work D:\OldNewiOS\outputs\firmware-research\aarch64-virt-smp-local
```

For actual execution, first use the existing `xcode-27` standalone AArch64
engine build with its opt-in `--tcg-interpreter` mode. Its receipt includes the
exact engine SHA and generated `config-host.h`; the run gate verifies both and
requires `CONFIG_TCG_INTERPRETER` with no hardware accelerator. It then runs
two cases against only the authored ELF: a two-vCPU positive case and a one-
vCPU PSCI-absent-CPU1 control. The VM uses TCG's single-thread scheduling, so
the check verifies guest secondary-vCPU wake/interrupt behavior without a JIT;
it does not measure parallel CPU speed.

```sh
python3 -B scripts/firmware/aarch64_engine_build.py \
  --work build/aarch64-engine-tci \
  --evidence build/aarch64-engine-tci/evidence \
  --tcg-interpreter

python3 -B scripts/firmware/aarch64_virt_smp_irq_check.py \
  --engine-report build/aarch64-engine-tci/evidence/aarch64-engine-build.json \
  --work build/aarch64-virt-smp-irq
```

Each case must exit within 40 seconds and write its dedicated semihost log.
The positive case passes only with exit status zero and the exact SMP marker.
The negative case passes only when the guest observes PSCI's invalid-parameter
response, emits its dedicated control marker and exits one. A generic QEMU
error, timeout, missing log, signal exit or the wrong marker cannot pass.
This is an independent bare ELF check in the macOS QEMU process. It does not
run inside the existing iOS Simulator or use the Simulator framebuffer/input
oracle; the J120-only Windows binary rejects generic `virt` before ELF load.
The check is not evidence about Apple hardware or the XR iOS guest.

The guest checks the PSCI context and both MPIDR affinities. Across each WFI,
it keeps IRQ masked until it sees the expected GIC pending interrupt. It then
unmasks IRQ and requires the real EL1 vector to acknowledge and complete it.
The vector checks the SGI sender and the local timer's pending status, and
records one interrupt per expected destination. The fixture proves that the
guest returns from WFI with the expected interrupt pending; measuring time
actually parked in the emulator would require a separate host trace. A runtime
gate should require the exact `SMP-IRQ PASS: SGI1 0->1; VTIMER27 CPU0=1
CPU1=1; WFI returned` output and exit status zero. A one-vCPU negative control
should fail without that marker. Suggested per-process timeout: 40 seconds;
guest-side counter timeout: 5 seconds.
