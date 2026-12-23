#!/usr/bin/env python3
"""Static contract for the QEMU vresearch101 system-device closure."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILDER = ROOT / "scripts/firmware/aarch64_ios_device_build.py"
DEVICE_CONFIG = ROOT / "scripts/firmware/vresearch101.devices.mak"

REQUIRED_CONFIGS = (
    "CONFIG_ARM_VIRT",
    "CONFIG_VRESEARCH101",
    "CONFIG_VIRTIO_PCI",
    "CONFIG_VIRTIO_BLK",
    "CONFIG_VIRTIO_INPUT",
    "CONFIG_USB_XHCI_PCI",
    "CONFIG_USB_HID",
)
REQUIRED_BOOT_FLAGS = (
    "CONFIG_FW_CFG_DMA",
    "CONFIG_SEMIHOSTING",
    "CONFIG_VIRTIO_MMIO",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(output: Path) -> dict:
    source = BUILDER.read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("aarch64_device_build_contract", BUILDER)
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load AArch64 device builder")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    config = module.VRESEARCH_DEVICE_CONFIG
    selected = {
        line.split("=", 1)[0]
        for line in config.splitlines()
        if line.endswith("=y") and not line.startswith("#")
    }
    checks = {
        "required_devices_selected": set(REQUIRED_CONFIGS) <= selected,
        "required_boot_flags_not_disabled": not any(
            line.split("=", 1)[0] in REQUIRED_BOOT_FLAGS and line.endswith("=n")
            for line in config.splitlines()
        ),
        "does_not_enable_device_catch_all": "CONFIG_PCI_DEVICES=y" not in config,
        "does_not_enable_unrelated_gpu": "CONFIG_VIRTIO_GPU=y" not in config,
        "writes_both_target_configs": ('arm_minimal.write_text(VRESEARCH_DEVICE_CONFIG' in source and
                                        'aarch64_minimal.write_text(VRESEARCH_DEVICE_CONFIG' in source),
        "modern_engine_uses_same_config": "VRESEARCH_CONFIG = (ROOT / 'scripts/firmware/vresearch101.devices.mak')" in
                                           (ROOT / "scripts/firmware/aarch64_engine_build.py").read_text(encoding="utf-8"),
        "queries_embed_link_closure": '"system_main.c.o" not in link_commands' in source,
        "never_links_standalone_executable": (
            'run([tc["ninja"], "-C", build_dir, "qemu-system-aarch64"]'
            not in source
        ),
    }
    if not all(checks.values()):
        failed = [name for name, passed in checks.items() if not passed]
        raise RuntimeError("AArch64 device configuration contract failed: " + ", ".join(failed))

    report = {
        "schema": 1,
        "scope": (
            "static QEMU vresearch101 device/configuration contract; full Kconfig closure "
            "still requires a native xcode-27 configure result"
        ),
        "checks": checks,
        "selected_configs": sorted(selected),
        "required_configs": list(REQUIRED_CONFIGS),
        "required_boot_flags": list(REQUIRED_BOOT_FLAGS),
        "source": {"path": str(BUILDER), "sha256": sha256(BUILDER)},
        "device_config_source": {"path": str(DEVICE_CONFIG), "sha256": sha256(DEVICE_CONFIG)},
        "guest_execution_proven": False,
        "ios_boot_proven": False,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.output), indent=2, sort_keys=True))
