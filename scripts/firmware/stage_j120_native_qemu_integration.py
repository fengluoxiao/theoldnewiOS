#!/usr/bin/env python3
"""Stage an opt-in native QEMU build overlay for the J120 peripheral fixture.

The pinned qemu-vphone checkout has no qtest framework and the product target
must not include this machine.  This overlay therefore adds the already
reviewed fixture source to a separate QEMU source tree behind
CONFIG_J120_PERIPHERAL_PROBE, together with a test-only AArch64 device config
and the native wrapper.  It never edits the pinned checkout and never turns
the product machine on.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage_j120_peripheral_probe as probe
from stage_j120_peripheral_probe import read_lf, sha256
import stage_j120_wdt_overlay as wdt_overlay


SOURCE_PIN = probe.SOURCE_PIN
MESON_ROOT = "meson.build"
MESON_ARM = "hw/arm/apple-silicon/meson.build"
MESON_INTC = "hw/intc/meson.build"
KCONFIG_ARM = "hw/arm/Kconfig"
MESON_I2C = "hw/i2c/meson.build"
KCONFIG_I2C = "hw/i2c/Kconfig"
MESON_WATCHDOG = "hw/watchdog/meson.build"
KCONFIG_WATCHDOG = "hw/watchdog/Kconfig"
PROFILE_NAME = "onfw-j120-peripheral-probe"
DEVICE_PROFILE = f"configs/devices/aarch64-softmmu/{PROFILE_NAME}.mak"
PROBE_SYMBOL = "CONFIG_J120_PERIPHERAL_PROBE"
PROBE_DEST = "hw/arm/apple-silicon/j120-peripheral-probe.c"
WRAPPER_DEST = "hw/arm/apple-silicon/firmware-j120-peripheral-probe-test.c"
PINNED_BUILD_FILES = {
    MESON_ROOT: "52cebfaf857b784b00c7ebf07f2be4be541a9276077162adce6ea04ed82c7f3c",
    MESON_ARM: "7f8d931f7deadfcd0e3e790f305e7c98f4a79b8bf070b04528491dd53cf62e8e",
    MESON_INTC: "74f3ce03c1f8cc40f1d55cf74e45959ff69a33155b2dd029b08ccaa3f565ee87",
    KCONFIG_ARM: "567d2f6b7af80eed42f4dfae25de05394a974442af4d7a0dd6f3d9d989ad5a19",
    MESON_I2C: "0253e91e7ee3ae4cc6534626161237e98783613f2975c03e462189318830a991",
    KCONFIG_I2C: "25f8d9cf775b5e6f4abbe506bdf52c4accd92f387393719a21459ce2fa308e56",
    MESON_WATCHDOG: "ec9b9ded70fc39016394c23023ca82994d69214ddda39cc488fe0387b1c8c86d",
    KCONFIG_WATCHDOG: "4a46c1575be47f39c834f84ac1dc2512b8d67d867682b26cde481cdac5c74e84",
    wdt_overlay.WDT_SOURCE: wdt_overlay.WDT_SOURCE_SHA256,
}


def replace_once(source: bytes, old: bytes, new: bytes, label: str) -> bytes:
    if source.count(old) != 1:
        raise ValueError(f"{label} anchor was not recognized exactly once")
    return source.replace(old, new, 1)


def patch_install_tree(meson: bytes) -> bytes:
    # Windows without Developer Mode rejects the convenience install-tree
    # symlinks. The standalone probe neither installs nor loads bundled data.
    # Leave the upstream post-configure step in all other configurations.
    postconf = b"meson.add_postconf_script(find_program('scripts/symlink-install-tree.py'))\n"
    meson = replace_once(meson, postconf + b"\n", b"", "install-tree post-configure step")
    config = b"config_host = keyval.load(meson.current_build_dir() / 'config-host.mak')\n"
    return replace_once(
        meson, config,
        config + b"\n"
        b"# The standalone Windows peripheral test does not use qemu-bundle.\n"
        b"if not (host_os == 'windows' and\n"
        b"        config_host['TARGET_DIRS'].split() == ['aarch64-softmmu'] and\n"
        b"        meson.get_external_property('aarch64-softmmu', 'default') == '"
        + PROFILE_NAME.encode("ascii") + b"')\n  " + postconf + b"endif\n",
        "host and target configuration for install-tree guard",
    )


def patch_mesons(arm: bytes, intc: bytes, kconfig: bytes,
                 watchdog: bytes, watchdog_kconfig: bytes
                 ) -> tuple[bytes, bytes, bytes, bytes, bytes]:
    # Use a single rule for each shared source so a combined configuration
    # does not build either file twice. No reference board is needed.
    arm = replace_once(
        arm, b"    'dt.c',\n", b"", "existing Apple DeviceTree source",
    )
    arm = replace_once(
        arm,
        b"\n))\n",
        b"\n))\n"
        b"arm_common_ss.add(when: 'CONFIG_APPLE_DT', if_true: files('dt.c'))\n"
        b"arm_ss.add(when: 'CONFIG_J120_PERIPHERAL_PROBE', if_true: files(\n"
        b"    'j120-peripheral-probe.c',\n"
        b"    'firmware-j120-peripheral-probe-test.c',\n"
        b"))\n",
        "Apple Silicon Meson fixture source",
    )
    intc = replace_once(
        intc,
        b"specific_ss.add(when: 'CONFIG_APPLE_SOC', if_true: files('apple_aic.c'))\n",
        b"specific_ss.add(when: 'CONFIG_APPLE_AIC', if_true: files('apple_aic.c'))\n"
        b"specific_ss.add(when: 'CONFIG_J120_PERIPHERAL_PROBE', "
        b"if_true: files('apple-aic-timebase.c'))\n",
        "Apple AIC and fixture timebase Meson sources",
    )
    kconfig = replace_once(
        kconfig,
        b"config APPLE_DART\n",
        b"config APPLE_AIC\n"
        b"    bool\n\n"
        b"config APPLE_DT\n"
        b"    bool\n\n"
        b"config J120_PERIPHERAL_PROBE\n"
        b"    bool\n"
        b"    depends on TCG && ARM && AARCH64\n"
        b"    select APPLE_AIC\n"
        b"    select APPLE_DT\n"
        b"    select APPLE_I2C\n"
        b"    select APPLE_UART\n"
        b"    select APPLE_WDT\n\n"
        b"config APPLE_DART\n",
        "J120 fixture Kconfig declaration",
    )
    kconfig = replace_once(
        kconfig,
        b"    select EXYNOS4 # UART\n",
        b"    select EXYNOS4 # UART\n"
        b"    select APPLE_AIC\n"
        b"    select APPLE_DT\n",
        "existing Apple SoC device dependencies",
    )
    watchdog = replace_once(
        watchdog,
        b"system_ss.add(when: 'CONFIG_APPLE_SOC', if_true: files('apple_wdt.c'))\n",
        b"system_ss.add(when: 'CONFIG_APPLE_SOC', if_true: files('apple_wdt.c'))\n"
        b"system_ss.add(when: 'CONFIG_APPLE_WDT', if_true: files('apple_wdt.c'))\n",
        "Apple WDT fixture Meson source",
    )
    watchdog_kconfig = replace_once(
        watchdog_kconfig,
        b"config ALLWINNER_WDT\n",
        b"config APPLE_WDT\n"
        b"    bool\n\n"
        b"config ALLWINNER_WDT\n",
        "Apple WDT Kconfig symbol",
    )
    return arm, intc, kconfig, watchdog, watchdog_kconfig


def patch_i2c(meson: bytes, kconfig: bytes) -> tuple[bytes, bytes]:
    # The I2C controller already has a distinct symbol. Both QEMU Apple
    # boards and the fixture use that one compiled implementation.
    meson = replace_once(
        meson, b"['CONFIG_APPLE_SOC', 'CONFIG_APPLE_I2C']", b"'CONFIG_APPLE_I2C'",
        "Apple I2C Meson rule",
    )
    kconfig = replace_once(
        kconfig,
        b"config APPLE_I2C\n    bool\n    select BITBANG_I2C\n    depends on APPLE_SOC\n",
        b"config APPLE_I2C\n    bool\n    select BITBANG_I2C\n"
        b"    depends on APPLE_SOC || J120_PERIPHERAL_PROBE\n",
        "Apple I2C fixture dependency",
    )
    return meson, kconfig


def stage(source: Path, output: Path) -> dict:
    source, output = source.resolve(), output.resolve()
    if source == output or source in output.parents or output in source.parents:
        raise ValueError("choose an overlay directory separate from the QEMU source")

    pinned, inputs = {}, {}
    for name, expected in {**probe.PINNED_QEMU_FILES, **PINNED_BUILD_FILES}.items():
        data = read_lf(source / name)
        actual = sha256(data)
        if actual != expected:
            raise ValueError(f"{name} does not match pinned QEMU {SOURCE_PIN}")
        pinned[name] = actual
        inputs[name] = data

    arm, intc, kconfig, watchdog, watchdog_kconfig = patch_mesons(
        inputs[MESON_ARM], inputs[MESON_INTC], inputs[KCONFIG_ARM],
        inputs[MESON_WATCHDOG], inputs[KCONFIG_WATCHDOG])
    i2c, i2c_kconfig = patch_i2c(inputs[MESON_I2C], inputs[KCONFIG_I2C])
    # Share all fixture and patched peripheral sources with the source-only overlay.
    files = probe.fixture_sources(inputs)
    files[PROBE_DEST] = files.pop(probe.PROBE_DEST)
    files[WRAPPER_DEST] = files.pop(probe.NATIVE_WRAPPER_DEST)
    files.update({
        MESON_ROOT: patch_install_tree(inputs[MESON_ROOT]),
        MESON_ARM: arm,
        MESON_INTC: intc,
        KCONFIG_ARM: kconfig,
        MESON_I2C: i2c,
        KCONFIG_I2C: i2c_kconfig,
        MESON_WATCHDOG: watchdog,
        KCONFIG_WATCHDOG: watchdog_kconfig,
        DEVICE_PROFILE: (
            b"# Test-only; never use in a product configuration.\n"
            b"CONFIG_J120_PERIPHERAL_PROBE=y\n"
        ),
    })
    receipt = {
        "schema": 1,
        "scope": "opt-in native QEMU source overlay for J120 peripheral fixture",
        "qemuSourcePin": SOURCE_PIN,
        "pinnedInputSha256": pinned,
        "overlaySha256": {name: sha256(data) for name, data in files.items()},
        "testOnlyConfig": PROBE_SYMBOL,
        "productMachineEnabled": False,
        "productConfigChanged": False,
        "pinnedQemuModified": False,
        "nativeFixtureSourceTreeOverlayReady": True,
        "nativeFixtureMesonWired": True,
        "nativeWdtOverlayIncluded": True,
        "nativeWdtExactJ120GeometryMapped": True,
        "nativeWdtIrq4AndW1cResetCovered": True,
        "nativeI2cFixtureIncluded": True,
        "nativeFixtureCompiled": False,
        "nativeFixtureExecuted": False,
        "guestExecution": False,
        "appleBootAuthorization": False,
        "springBoardVisible": False,
        "guestTouchRoundTrip": False,
    }
    files["native-integration-receipt.json"] = (
        json.dumps(receipt, indent=2, sort_keys=True) + "\n"
    ).encode()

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
