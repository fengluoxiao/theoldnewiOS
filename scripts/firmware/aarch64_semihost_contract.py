#!/usr/bin/env python3
"""Check the pinned QEMU A64 semihost implementation used by the M0 ROM."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def audit(source: Path, output: Path) -> dict:
    translate = source / "target/arm/tcg/translate-a64.c"
    semi = source / "semihosting/arm-compat-semi.c"
    if not translate.is_file() or not semi.is_file():
        raise RuntimeError("pinned QEMU A64 semihost sources are missing")
    t = translate.read_text(encoding="utf-8", errors="replace")
    s = semi.read_text(encoding="utf-8", errors="replace")
    checks = {
        "a64_hlt_f000": "a->imm == 0xf000" in t,
        "semihost_enabled_gate": "semihosting_enabled" in t,
        "sys_exit": "TARGET_SYS_EXIT" in s,
        "a64_exit_parameter_block": "A64 version of SYS_EXIT takes a parameter block" in s,
        "application_exit_reason": "ADP_Stopped_ApplicationExit" in s,
    }
    if not all(checks.values()):
        raise RuntimeError("A64 semihost contract failed: " + repr(checks))
    report = {
        "schema": 1,
        "scope": "static pinned QEMU semihost source contract; no QEMU execution",
        "checks": checks,
        "sources": {
            "translate_a64": {"path": str(translate), "sha256": sha(translate)},
            "arm_compat_semi": {"path": str(semi), "sha256": sha(semi)},
        },
        "guest_execution": False,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu-source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.qemu_source, args.output), indent=2, sort_keys=True))
