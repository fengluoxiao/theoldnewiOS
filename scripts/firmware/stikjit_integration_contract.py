#!/usr/bin/env python3
"""Check the StikJIT/StikDebug integration boundary without enabling JIT.

This is a source/API contract only. It deliberately never opens a pairing file,
creates an RSD tunnel, mounts a DDI, attaches to a process, or executes a guest.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "docs/ios27-jit-provider-stikjit-20261222.md"

EXPECTED = {
    "StikJIT": "a9ccad90c7a8cb547f77ff338890e6633a65ac43",
    "StikDebug": "a70698fb4d720c8dfcbe98b444e28ebfb8fe2b36",
}

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def audit(output: Path) -> dict:
    text = REPORT.read_text(encoding="utf-8")
    checks = {
        "report_present": REPORT.is_file(),
        "mentions_get_task_allow": "get-task-allow" in text,
        "mentions_pairing_and_rsd": "pairing" in text and "RSD" in text,
        "mentions_ddi": "Developer Disk Image" in text,
        "mentions_universal_breakpoint": "brk #0xf00d" in text,
        "separates_provider_from_guest_cpu": "ARM64 guest CPU" in text and "virtual SoC" in text,
        "preserves_no_jit_legacy_boundary": "old ARM32 no-JIT compatibility" in text,
        "does_not_claim_boot_success": "not evidence that JIT was enabled" in text,
    }
    if not all(checks.values()):
        missing = [name for name, ok in checks.items() if not ok]
        raise RuntimeError("StikJIT integration contract failed: " + ", ".join(missing))
    result = {
        "schema": 1,
        "scope": "static StikJIT/StikDebug API boundary; no device or guest execution",
        "checks": checks,
        "upstream_snapshots": EXPECTED,
        "report": {"path": str(REPORT), "sha256": sha(REPORT)},
        "jit_provider": {
            "host_os_gate": "iOS 17.4+",
            "required_entitlement": "get-task-allow",
            "helper_process_required": True,
            "guest_execution_proven": False,
            "full_system_boot_proven": False,
        },
        "next_boundary": "add a separately signed iOS27 helper/host target and run the authored AArch64 ROM before XNU integration",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/stikjit-integration-contract/contract.json"))
    args = parser.parse_args()
    print(json.dumps(audit(args.output), indent=2, sort_keys=True))
