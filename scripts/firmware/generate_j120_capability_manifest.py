#!/usr/bin/env python3
"""Generate a conservative, source-backed J120/T8011 capability manifest.

This tool deliberately treats a matching source file as *not* being a validated
T8011 device.  The pinned QEMU fixture only exercises the four devices listed in
the native receipt, so every other node stays behind an explicit validation
gate.  The manifest is intended to make a failed launch explainable before a
guest is started; it is not a boot loader and never relaxes signature checks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable


SCHEMA = 1

# Exact fixture evidence.  Keep this list small and tied to the receipt rather
# than inferring success from a filename or from a QOM class existing.
VALIDATED_PATHS = {
    "/device-tree/arm-io/aic": "AIC IRQ routing and pending",
    "/device-tree/arm-io/aic-timebase": "AIC1 timebase progression",
    "/device-tree/arm-io/uart0": "Samsung UART RX IRQ/FIFO/reset",
    "/device-tree/arm-io/wdt": "WDT IRQ4/reset/scratch/re-arm/W1C",
}

# A source implementation can be reused as a starting point, but the J120 DT
# geometry, reset values and interrupt semantics still need a T8011 fixture.
SOURCE_CANDIDATES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("aic,1", ("hw/intc/apple_aic.c",)),
    ("aic-timebase", ("hw/intc/apple-aic-timebase.c",)),
    ("wdt,t8011", ("hw/watchdog/apple_wdt.c",)),
    ("uart-1,samsung", ("hw/char/apple_uart.c",)),
    ("dart,t8011", ("hw/arm/apple-silicon/dart.c",)),
    ("nvme-mmu,t8011", ("hw/block/apple-silicon/nvme_mmu.c",)),
    ("gpio,t8011", ("hw/gpio/apple_gpio.c",)),
    ("i2c,t8011", ("hw/i2c/apple_i2c.c",)),
    ("spi-1,samsung", ("hw/ssi/apple_spi.c",)),
    ("usb-complex,t8011", ("hw/usb/apple_otg.c", "hw/usb/apple_typec.c")),
    ("disp0,t8011", (
        "hw/display/apple_displaypipe_v2.c",
        "hw/display/apple_displaypipe_v4.c",
    )),
    ("gpu,t8011", (
        "hw/display/apple-gfx.c",
        "hw/display/apple-gfx-mmio.c",
        "hw/arm/apple-silicon/gfx_asc_fw.c",
    )),
    ("apcie,t8011", ("hw/pci-host/apcie.c",)),
    ("iop,t8011", (
        "hw/misc/apple-silicon/aop.c",
        "hw/arm/apple-silicon/sep.c",
        "hw/arm/apple-silicon/sep-sim.c",
    )),
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _compat(node: dict[str, Any]) -> set[str]:
    return {str(item) for item in node.get("compatible", [])}


def _candidate_sources(node: dict[str, Any], qemu_source: Path) -> list[str]:
    compatible = _compat(node)
    paths: list[str] = []
    for token, candidates in SOURCE_CANDIDATES:
        if token in compatible or token == "aic-timebase" and node.get("path", "").endswith("/aic-timebase"):
            for candidate in candidates:
                if (qemu_source / candidate).is_file():
                    paths.append(candidate)
    return sorted(set(paths))


def classify_node(node: dict[str, Any], qemu_source: Path) -> dict[str, Any]:
    path = str(node.get("path", ""))
    compatible = sorted(_compat(node))
    sources = _candidate_sources(node, qemu_source)

    if path in VALIDATED_PATHS:
        status = "validated_fixture"
        reason = VALIDATED_PATHS[path]
    elif path in {"/device-tree", "/device-tree/cpus"}:
        status = "metadata_only"
        reason = "DT identity is recorded; no machine or CPU reset path is provided"
    elif any(item.startswith("apple,hurricane") for item in compatible):
        status = "missing_hurricane_cpu"
        reason = "no Apple Hurricane/Zephyr CPU class or reset handoff in pinned QEMU"
    elif "arm-io,t8011" in compatible:
        status = "missing_t8011_machine"
        reason = "no T8011 board/arm-io machine wires this DT into a guest"
    elif "pmgr1,t8011" in compatible or "nco,t8011" in compatible:
        status = "missing_t8011_model"
        reason = "J120 power/clock manager has no validated model"
    elif sources:
        status = "source_present_needs_t8011_validation"
        reason = "generic Apple source exists, but J120 register/reset/IRQ behavior is unvalidated"
    else:
        status = "missing_t8011_model"
        reason = "no pinned QEMU implementation matched this J120-compatible node"

    return {
        "path": path,
        "compatible": compatible,
        "status": status,
        "reason": reason,
        "source_candidates": sources,
        "reg_words_le": list(node.get("reg_words_le", [])),
        "interrupt_words_le": list(node.get("interrupt_words_le", [])),
    }


def _read_receipt(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("native receipt must be a JSON object")
    return value


def generate(audit_path: Path, qemu_source: Path, receipt_path: Path) -> dict[str, Any]:
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    receipt = _read_receipt(receipt_path)
    nodes = audit.get("selected_boot_hardware_nodes")
    if not isinstance(nodes, list) or not nodes:
        raise ValueError("audit has no selected_boot_hardware_nodes")
    classified = [classify_node(node, qemu_source) for node in nodes]

    blocked_reasons = [
        "no T8011/J120 machine is registered in the pinned QEMU",
        "no Hurricane/Zephyr CPU reset path is registered",
        "Apple firmware is not loaded or guest-executed",
        "Apple boot authorization and signature verification are not established",
    ]
    if not receipt.get("appleBootAuthorization", False):
        blocked_reasons.append("native fixture receipt appleBootAuthorization=false")
    if not receipt.get("guestVcpuRun", False):
        blocked_reasons.append("native fixture receipt guestVcpuRun=false")

    counts: dict[str, int] = {}
    for item in classified:
        counts[item["status"]] = counts.get(item["status"], 0) + 1

    return {
        "schema": SCHEMA,
        "scope": (
            "Static J120/T8011 capability gate for iPad7,1/21H461; source and "
            "fixture evidence only, never a claim of guest boot"
        ),
        "launch_gate": {
            "status": "blocked",
            "reasons": blocked_reasons,
            "springBoardVisible": bool(receipt.get("springBoardVisible", False)),
            "guestTouchRoundTrip": bool(receipt.get("guestTouchRoundTrip", False)),
        },
        "inputs": {
            "audit": {
                "path": str(audit_path.resolve()),
                "sha256": sha256(audit_path),
                "deviceTreeDecodedSha256": audit.get("inputs", {}).get("decoded", {}).get("sha256"),
            },
            "qemuSource": {
                "path": str(qemu_source.resolve()),
                "sourcePin": receipt.get("qemuSourcePin"),
            },
            "nativeReceipt": {
                "path": str(receipt_path.resolve()),
                "sha256": sha256(receipt_path),
                "machineList": receipt.get("machineList", []),
                "qomRealized": receipt.get("qomRealized", []),
                "mmioChecked": receipt.get("mmioChecked", []),
            },
        },
        "summary": {
            "selectedNodeCount": len(classified),
            "statusCounts": dict(sorted(counts.items())),
            "t8011MachinePresent": bool(receipt.get("t8011MachinePresent", False)),
            "nativeFixtureCompiled": bool(receipt.get("nativeFixtureCompiled", False)),
            "nativeFixtureExecuted": bool(receipt.get("nativeFixtureExecuted", False)),
        },
        "nodes": classified,
    }


def markdown(manifest: dict[str, Any]) -> str:
    lines = [
        "# J120/T8011 capability gate",
        "",
        f"Launch gate: **{manifest['launch_gate']['status']}**",
        "",
        "This is a static source/fixture report. It does not boot iBoot, XNU, launchd or SpringBoard.",
        "",
        "## Blocking reasons",
        "",
    ]
    lines.extend(f"- {reason}" for reason in manifest["launch_gate"]["reasons"])
    lines.extend(["", "## Node classification", "", "| DT node | Status | Source evidence |", "|---|---|---|"])
    for node in manifest["nodes"]:
        source = ", ".join(node["source_candidates"]) or "—"
        lines.append(f"| `{node['path']}` | `{node['status']}` | {source} |")
    lines.extend([
        "",
        "## Fixture evidence",
        "",
        "- QOM/MMIO fixture: AIC, AIC1 timebase, Samsung UART and WDT.",
        "- Guest CPU execution: false.",
        "- Apple boot authorization: false.",
        "- SpringBoard visible: false.",
        "- Guest touch round trip: false.",
    ])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--qemu-source", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--markdown", type=Path)
    args = parser.parse_args()

    manifest = generate(args.audit, args.qemu_source, args.receipt)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown(manifest), encoding="utf-8")
    print(json.dumps({"output": str(args.output), "status": manifest["launch_gate"]["status"], "summary": manifest["summary"]}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
