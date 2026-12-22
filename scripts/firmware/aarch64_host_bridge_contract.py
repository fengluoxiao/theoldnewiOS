#!/usr/bin/env python3
"""Static contract for the AArch64 iOS host bridge."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HEADER = ROOT / "firmware/engine/aarch64_host_bridge.h"
SOURCE = ROOT / "firmware/engine/aarch64_host_bridge.c"

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def audit(output: Path) -> dict:
    header = HEADER.read_text(encoding="utf-8")
    source = SOURCE.read_text(encoding="utf-8")
    required = [
        "onios_aarch64_host_load_elf", "onios_aarch64_host_prepare",
        "onios_aarch64_host_guest_started", "onios_aarch64_host_semihost_writec",
        "onios_aarch64_host_guest_exit", "onios_aarch64_host_fail",
        "onios_aarch64_host_full_system",
        "ONIOS_AARCH64_HOST_READY", "ONIOS_AARCH64_HOST_RUNNING",
        "EM_AARCH64", "PT_LOAD", "full_system",
    ]
    checks = {name: name in header or name in source for name in required}
    checks.update({
        "explicit_no_cpu_claim": "contains no CPU implementation" in header,
        "explicit_no_execution_on_load": "No guest instruction runs here" in header,
        "bounds_checked": "guest_end > ram_end" in source and "vaddr < host->config.ram_base" in source,
        "ram_overflow_checked": "add_ok(config->ram_base, config->ram_size" in source and "add_ok(host->config.ram_base, host->config.ram_size" in source,
        "jit_ready_gate": "translator_uses_jit && !host->jit_ready" in source and "onios_aarch64_host_set_jit_ready" in header,
        "jit_gate_records_error": "host->error = -25" in source,
        "entry_checked": "entry_in_load" in source,
        "entry_executable_checked": "flags & 1u" in source,
        "full_system_skips_ram_allocation": (
            "if (!config->full_system) {" in source
            and "host->ram = (uint8_t *)calloc" in source
        ),
        "full_system_rejects_elf_loader": (
            "if (host && host->config.full_system) return -27;" in source
        ),
        "full_system_prepares_from_new": (
            "if (host->state != ONIOS_AARCH64_HOST_NEW) return -20;" in source
        ),
        "full_system_accepts_tcg_pc": (
            "if (!host->config.full_system &&" in source
        ),
        "full_system_query_exported": (
            "bool onios_aarch64_host_full_system(" in header
        ),
    })
    if not all(checks.values()):
        raise RuntimeError("AArch64 host bridge contract failed: " + ", ".join(k for k, v in checks.items() if not v))
    report = {
        "schema": 1,
        "scope": "static host lifecycle/ELF bounds contract; no guest CPU execution",
        "checks": checks,
        "sources": {
            "header": {"path": str(HEADER), "sha256": sha(HEADER)},
            "source": {"path": str(SOURCE), "sha256": sha(SOURCE)},
        },
        "state_order": ["NEW", "LOADED", "READY", "RUNNING", "EXITED/FAILED"],
        "full_system_state_order": ["NEW", "READY", "RUNNING", "EXITED/FAILED"],
        "guest_execution_proven": False,
        "next_boundary": "wire this contract to the embedded qemu-system-aarch64 adapter and execute the authored ROM on xcode-27",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, default=Path("build/aarch64-host-bridge-contract/contract.json"))
    a = p.parse_args()
    print(json.dumps(audit(a.output), indent=2, sort_keys=True))
