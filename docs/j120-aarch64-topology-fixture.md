# J120 generic AArch64 topology fixture

The repository contains `scripts/firmware/j120_aarch64_topology_fixture.py`, an
offline state machine bound to the decoded J120 DeviceTree. It checks the
publicly observable three-CPU topology (CPU0 running, CPU1/CPU2 waiting), exact
logical-ID/affinity release, secondary execution blocking before release, and
cold-reset re-holding.

This is a generic authored fixture. It does not model Hurricane CPUID, PMGR
release registers, reset vectors, ROM, firmware, QEMU board registration, Apple
boot authorization, or guest execution. The external receipt at
`D:/OldNewiOS/outputs/firmware-research/j120-topology-20261225/` records 9/9
checks and keeps those production fields false.
