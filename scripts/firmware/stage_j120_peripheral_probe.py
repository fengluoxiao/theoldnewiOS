#!/usr/bin/env python3
"""Stage the opt-in, peripheral-only J120 wiring probe.

The probe is intentionally outside every production QEMU build. It uses a
generic Cortex-A57 only to exercise the pinned Apple AIC, Apple S5L UART,
separate AIC1 timebase, Apple WDT, and four Apple I2C controllers at the
J120 device-tree addresses.
This command copies the test-only machine and its native fixture wrapper into
a separate overlay and never edits the pinned checkout or enables a product
machine.  The pinned fork has no qtest framework, so the wrapper is staged for
a future native QEMU runner rather than being called a qtest result.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys


SOURCE_PIN = "9b73f1542ce55f7e14e933efb3cdd7079621731d"
PINNED_QEMU_FILES = {
    "hw/intc/apple_aic.c": "70fd665c739705e0f6ad54187db9f1bdeebb5ed17d7cb7421564ef102fb19938",
    "hw/char/apple_uart.c": "6ae05a719edebc237b4358af5a0c989cefde945df7dcfd8a8969509b9d88dd27",
    "hw/arm/apple-silicon/dt.c": "b9599bc1f4275aa4c2b9f6797c71a3110d9a9270cbf9e549dac13873e07ca6ad",
    "include/hw/char/apple_uart.h": "d37a44aaf93e5ce49d6cab42048f1961c8dbebfbba65b30f5f529cc8ccb5f6e6",
    "include/hw/intc/apple_aic.h": "e4a58fa67e0d4c746e09b06df32da6ac50ccf67dccdba1d1090dd49cf25ff0d0",
    "hw/watchdog/apple_wdt.c": "5d8ae5ee8470567558289621816f0e05de1a2ef2ad26899b3aff11418d966659",
    "hw/i2c/apple_i2c.c": "054abea4eb809eacde33d3ba4cb5096322be990485de1559f6dcdf7d47f4865f",
    "include/hw/i2c/apple_i2c.h": "0b4808197313511fc62a768d26748b04a93b65c79b6675e990a2f2d7cfdb870d",
}
ROOT = Path(__file__).resolve().parents[2]
PROBE = ROOT / "firmware/engine/j120-peripheral-probe.c"
NATIVE_WRAPPER = ROOT / "tests/firmware-j120-peripheral-probe-test.c"
FIXTURE_HEADER = ROOT / "firmware/engine/j120-peripheral-probe.h"
TIMEBASE_C = ROOT / "firmware/engine/apple-aic-timebase.c"
TIMEBASE_H = ROOT / "firmware/engine/apple-aic-timebase.h"
UART_IRQ_HEADER = ROOT / "firmware/engine/apple-uart-rx-irq-semantics.h"
sys.path.insert(0, str(ROOT / "scripts/firmware"))
import patch_qemu_apple_uart_rx_irq as uart_overlay
import patch_qemu_apple_aic_reset as aic_reset_overlay
import stage_j120_wdt_overlay as wdt_overlay

PROBE_DEST = "firmware/engine/j120-peripheral-probe.c"
NATIVE_WRAPPER_DEST = "tests/firmware-j120-peripheral-probe-test.c"
FIXTURE_HEADER_DEST = "include/hw/arm/apple-silicon/j120-peripheral-probe.h"
TIMEBASE_C_DEST = "hw/intc/apple-aic-timebase.c"
TIMEBASE_H_DEST = "include/hw/intc/apple-aic-timebase.h"
UART_SOURCE_DEST = "hw/char/apple_uart.c"
UART_HEADER_DEST = "include/hw/char/apple_uart_irq_semantics.h"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_lf(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def fixture_sources(qemu_inputs: dict[str, bytes]) -> dict[str, bytes]:
    """Use identical fixture and peripheral sources in both staging modes."""
    return {
        PROBE_DEST: read_lf(PROBE),
        NATIVE_WRAPPER_DEST: read_lf(NATIVE_WRAPPER),
        FIXTURE_HEADER_DEST: read_lf(FIXTURE_HEADER),
        TIMEBASE_C_DEST: read_lf(TIMEBASE_C),
        TIMEBASE_H_DEST: read_lf(TIMEBASE_H),
        "hw/intc/apple_aic.c": aic_reset_overlay.patch_source(
            qemu_inputs["hw/intc/apple_aic.c"]),
        UART_SOURCE_DEST: uart_overlay.patch_source(qemu_inputs[UART_SOURCE_DEST]),
        UART_HEADER_DEST: read_lf(UART_IRQ_HEADER),
        wdt_overlay.WDT_SOURCE: wdt_overlay.patch_source(
            qemu_inputs[wdt_overlay.WDT_SOURCE]),
        wdt_overlay.HEADER_TARGET: read_lf(ROOT / wdt_overlay.HEADER_SOURCE),
    }


def stage(source: Path, output: Path) -> dict:
    source, output = source.resolve(), output.resolve()
    if source == output or source in output.parents or output in source.parents:
        raise ValueError("choose an overlay directory separate from the QEMU source")

    qemu_hashes, qemu_inputs = {}, {}
    for name, expected in PINNED_QEMU_FILES.items():
        path = source / name
        if not path.is_file():
            raise FileNotFoundError(path)
        data = read_lf(path)
        actual = sha256(data)
        if actual != expected:
            raise ValueError(f"{name} does not match pinned QEMU {SOURCE_PIN}")
        qemu_hashes[name] = actual
        qemu_inputs[name] = data
    files = fixture_sources(qemu_inputs)
    # This checkout intentionally has no qtest/libqtest implementation.  A
    # staged native wrapper must therefore remain visibly design-only until a
    # future source checkout supplies a runner and a native build runs.
    qtest_framework_present = any((source / path).exists() for path in (
        "tests/qtest/libqtest.c", "tests/qtest/libqtest.h", "tests/libqtest.c",
    ))
    receipt = {
        "schema": 1,
        "scope": "test-only J120 peripheral wiring probe; generic Cortex-A57",
        "qemuSourcePin": SOURCE_PIN,
        "pinnedQemuSourceSha256": qemu_hashes,
        "overlaySha256": {name: sha256(data) for name, data in files.items()},
        "addresses": {
            "aic0": "0x20e100000",
            "aic1Timebase": "0x20e108000",
            "uart0": "0x20a0c0000",
            "uart0Irq": 216,
            "wdtMain": "0x2102b0000",
            "wdtMainSize": "0x4000",
            "wdtScratch": "0x2102b8020",
            "wdtScratchSize": "0x4",
            "wdtIrq": 4,
            "i2cBase": [f"{0x20a110000 + i * 0x1000:#x}" for i in range(4)],
            "i2cSize": "0x1000",
            "i2cIrq": [230, 231, 232, 233],
        },
        "genericCpu": "cortex-a57",
        "t8011CpuModel": False,
        "uartRxStatusIrqOverlayIncluded": True,
        "aicResetOutputDeassertionOverlayIncluded": True,
        "aicResetPreservesExternalSourceState": True,
        "wdtCounterDeadlineAndW1cOverlayIncluded": True,
        "nativeFixtureRequiresStagedUartOverlay": True,
        "nativeFixtureRequiresStagedAicResetOverlay": True,
        "nativeFixtureRequiresStagedWdtOverlay": True,
        "nativeFixtureResetRequiresUartIrqOverlay": True,
        "nativeFixtureChecksWdtThresholdW1cAndReset": True,
        "nativeFixtureChecksRawAicSourceAfterDrain": True,
        "nativeI2cFixtureIncluded": True,
        "nativeFixtureWrapperIncluded": True,
        "nativeFixtureCompiled": False,
        "nativeFixtureExecuted": False,
        "nativeFixtureSuccessMarker":
        "J120 peripheral fixture: PASS (QOM/MMIO/UART/I2C/AIC/AIC1/WDT/reset)",
        "productionMachineEnabled": False,
        "pinnedQemuModified": False,
        "qtestFrameworkPresentInPinnedCheckout": qtest_framework_present,
        "qtestCompiled": False,
        "qtestExecuted": False,
        "guestExecution": False,
        "appleBootAuthorization": False,
        "springBoardVisible": False,
        "guestTouchRoundTrip": False,
    }
    files["probe-receipt.json"] = (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode()

    for name, data in files.items():
        target = output / name
        if not target.resolve().is_relative_to(output):
            raise ValueError(f"overlay output escapes destination: {target}")
        if target.exists() and target.read_bytes() != data:
            raise FileExistsError(f"refusing to overwrite unrelated file: {target}")
    for name, data in files.items():
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            with target.open("xb") as stream:
                stream.write(data)
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu-source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(stage(args.qemu_source, args.output), indent=2, sort_keys=True))
