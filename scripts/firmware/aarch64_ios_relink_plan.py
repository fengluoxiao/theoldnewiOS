#!/usr/bin/env python3
"""Produce an auditable iOS dylib relink plan from the AArch64 QEMU link line.

The plan is intentionally not a linker invocation. It identifies the exact
system/main object to replace with the iOS entry/UI glue and records the source
hashes. A later Xcode27 job can compile those glue objects for an iOS SDK and
link them against the same AArch64 archive closure.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shlex

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def plan(report_path: Path, qemu_source: Path, output: Path) -> dict:
    report = json.loads(report_path.read_text(encoding="utf-8"))
    link = report.get("embedded_link_contract", {}).get("link_command", [])
    main = report.get("embedded_link_contract", {}).get("system_main_object")
    if not link or not main or main not in link:
        raise RuntimeError("AArch64 engine report has no usable system/main link contract")
    glue = [qemu_source / "contrib/ios-app/qemu-ios-entry.c",
            qemu_source / "contrib/ios-app/qemu-ios-ui.c",
            qemu_source / "contrib/macos-app/qemu-macos-extras.c"]
    missing = [str(path) for path in glue if not path.is_file()]
    if missing:
        raise RuntimeError("QEMU source is missing iOS glue: " + repr(missing))
    replacement = []
    for arg in link:
        if arg == main:
            replacement.extend(["qemu-ios-entry.o", "qemu-ios-ui.o", "qemu-macos-extras.o"])
        else:
            replacement.append(arg)
    result = {
        "schema": 1,
        "status": "relink-plan-only; no iOS dylib linked",
        "qemu_commit": report.get("qemu_commit"),
        "system_main_object": main,
        "original_link": link,
        "replacement_link": replacement,
        "glue_sources": [{"path": str(path), "sha256": sha(path)} for path in glue],
        "host_bridge": {
            "header": "firmware/engine/aarch64_host_bridge.h",
            "source": "firmware/engine/aarch64_host_bridge.c",
            "required_before_qemu_entry": [
                "JIT provider ready when TCG is used",
                "QEMU-owned full system or validated ELF64 ROM",
                "QEMU display/input/serial glue linked",
            ],
        },
        "ios_sdk_target": "arm64-apple-ios27.0-simulator or arm64-apple-ios27.0",
        "guest_execution": False,
        "ios_dylib_built": False,
        "next_boundary": "compile glue and host bridge with Xcode27 SDK, link the AArch64 closure, then run an iOS27 Simulator ROM probe",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine-report", type=Path, required=True)
    parser.add_argument("--qemu-source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(plan(args.engine_report, args.qemu_source, args.output), indent=2, sort_keys=True))
