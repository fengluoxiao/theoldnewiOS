#!/usr/bin/env python3
from __future__ import annotations
import argparse, hashlib, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "tests/aarch64_ios_host_contract.m"

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def audit(output: Path) -> dict:
    text = SOURCE.read_text(encoding="utf-8")
    required = ["dlopen", "qemu_ios_main", "qemu_ios_bind_host_bridge",
                "qemu_ios_guest_started_cpu", "qemu_ios_guest_console_cpu",
                "qemu_ios_guest_exit_cpu",
                "onios_aarch64_host_create", "onios_aarch64_host_prepare",
                "onios_aarch64_host_guest_started", "onios_aarch64_host_guest_exit",
                "AARCH64_IOS_DYLIB_LOADED"]
    checks = {item: item in text for item in required}
    if not all(checks.values()):
        raise RuntimeError("iOS AArch64 dylib contract failed: " + repr(checks))
    report = {"schema": 1, "scope": "static iOS dylib load contract; no Simulator/device execution",
              "checks": checks, "source": {"path": str(SOURCE), "sha256": sha(SOURCE)},
              "dylib_loaded": False, "guest_execution": False, "ios_boot": False}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.output), indent=2, sort_keys=True))
