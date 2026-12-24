#!/usr/bin/env python3
"""Run an authored ROM through the embedded full-system QEMU in iOS27 Simulator."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import platform
import shutil
import struct
import time
import uuid

if __package__:
    from . import graphics_check as graphics
    from .aarch64_guest_elf_contract import build as build_guest
else:
    import graphics_check as graphics
    from aarch64_guest_elf_contract import build as build_guest

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = "com.fengluoxiao.oldnewios.aarch64-host-probe"
TARGET = "arm64-apple-ios16.0-simulator"
EXPECTED = "ABCTD"
EXPECTED_TRANSITIONS = [2, 3, 4]  # READY, RUNNING, EXITED from aarch64_host_bridge.h.
EXPORTS = (
    "qemu_ios_main",
    "qemu_ios_bind_host_bridge",
    "qemu_ios_jit_regions_ready", "qemu_ios_cancel_jit_start",
    "qemu_ios_guest_started_cpu",
    "qemu_ios_guest_console_cpu",
    "qemu_ios_guest_serial",
    "qemu_ios_guest_exit_cpu",
    "onios_aarch64_host_create",
    "onios_aarch64_host_destroy",
    "onios_aarch64_host_load_elf",
    "onios_aarch64_host_prepare",
    "onios_aarch64_host_set_jit_ready",
    "onios_aarch64_host_guest_started",
    "onios_aarch64_host_semihost_writec",
    "onios_aarch64_host_guest_exit",
    "onios_aarch64_host_fail",
    "onios_aarch64_host_state",
    "onios_aarch64_host_entry",
    "onios_aarch64_host_exit_status",
    "onios_aarch64_host_error",
    "onios_aarch64_host_full_system",
    "qemu_ios_ui_attach",
    "qemu_ios_ui_detach",
    "qemu_ios_ui_display_info",
    "qemu_ios_ui_copy_frame",
    "qemu_ios_ui_touch",
    "qemu_ios_ui_tablet_touch",
    "qemu_ios_ui_home",
    "qemu_ios_ui_shutdown",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")


def inspect_dylib(path: Path) -> dict:
    data = path.read_bytes()
    if len(data) < 32:
        raise RuntimeError("AArch64 dylib is truncated")
    magic, cpu, subtype, filetype, count, command_bytes, flags, reserved = (
        struct.unpack_from("<8I", data))
    if magic != 0xFEEDFACF or cpu != 0x0100000C or filetype != 6:
        raise RuntimeError("Expected thin arm64 Mach-O dylib")
    cursor, platforms = 32, []
    for _ in range(count):
        command, size = struct.unpack_from("<II", data, cursor)
        if size < 8 or cursor + size > 32 + command_bytes:
            raise RuntimeError("Malformed Mach-O load command")
        if command == 0x32:
            platforms.append(struct.unpack_from("<I", data, cursor + 8)[0])
        cursor += size
    if platforms != [7]:
        raise RuntimeError("Expected only iOS Simulator platform 7: " +
                           repr(platforms))
    code, symbols = graphics.command(["xcrun", "nm", "-gU", path], timeout=60)
    if code or any(("_" + name) not in symbols for name in EXPORTS):
        raise RuntimeError("AArch64 dylib is missing required exported symbols")
    return {
        "architecture": "arm64",
        "filetype": "MH_DYLIB",
        "platform": 7,
        "platforms": platforms,
        "sha256": sha256(path),
        "size": len(data),
        "exports_verified": list(EXPORTS),
    }


def build_app(library: Path, rom: Path, toolchain: dict, work: Path) -> Path:
    sdk = toolchain["sdk_path"]
    clang = graphics.command(
        ["xcrun", "--sdk", "iphonesimulator", "-f", "clang"],
        timeout=30)[1].strip()
    app = work / "AArch64Host.app"
    frameworks = app / "Frameworks"
    frameworks.mkdir(parents=True, exist_ok=True)
    embedded = frameworks / "libAArch64System.dylib"
    shutil.copyfile(library, embedded)
    shutil.copyfile(rom, app / rom.name)
    binary = app / "AArch64Host"
    source = ROOT / "tests/aarch64_ios_app_driver.m"
    compile_args = [
        clang, "-target", TARGET, "-isysroot", sdk, "-O2",
        "-fobjc-arc", "-fblocks", "-fmodules", "-Wall",
        "-Werror=incompatible-pointer-types", source,
        "-Wl,-rpath,@executable_path/Frameworks",
        "-framework", "UIKit", "-framework", "Foundation", "-ldl",
        "-o", binary,
    ]
    graphics.command(compile_args, timeout=180)
    sdk_version = toolchain["sdk_version"]
    info = {
        "CFBundleDevelopmentRegion": "en",
        "CFBundleExecutable": binary.name,
        "CFBundleIdentifier": BUNDLE,
        "CFBundleName": "AArch64Host",
        "CFBundlePackageType": "APPL",
        "CFBundleVersion": "1",
        "CFBundleShortVersionString": "1.0",
        "MinimumOSVersion": "16.0",
        "LSRequiresIPhoneOS": True,
        "UIDeviceFamily": [1],
        "DTPlatformName": "iphonesimulator",
        "DTSDKName": "iphonesimulator" + sdk_version,
        "CFBundleSupportedPlatforms": ["iPhoneSimulator"],
        "UISupportedInterfaceOrientations": ["UIInterfaceOrientationPortrait"],
        "UIApplicationSceneManifest": {
            "UIApplicationSupportsMultipleScenes": False,
            "UISceneConfigurations": {
                "UIWindowSceneSessionRoleApplication": [{
                    "UISceneConfigurationName": "AArch64Host",
                    "UISceneDelegateClassName": "AArch64HostScene",
                }],
            },
        },
    }
    with (app / "Info.plist").open("wb") as stream:
        plistlib.dump(info, stream, fmt=plistlib.FMT_BINARY)
    graphics.command(["codesign", "--force", "--sign", "-", embedded], timeout=30)
    graphics.command(["codesign", "--force", "--sign", "-", app], timeout=60)
    graphics.command(["codesign", "--verify", "--deep", "--strict", app], timeout=30)
    return app


def validate_state(state: dict) -> dict:
    transitions = state.get("bridge_transitions")
    output = state.get("guest_output")
    exit_keys = ("engine_exit_status", "bridge_exit_status", "bridge_error")
    if (state.get("phase") != "completed" or state.get("result") != "pass" or
            state.get("engine_returned") is not True or
            any(type(state.get(key)) is not int or state[key] != 0
                for key in exit_keys) or
            state.get("engine_joined") is not True or
            state.get("guest_executed") is not True or
            state.get("touch_requests_queued") is not True or
            state.get("guest_touch_verified") is not True or
            not isinstance(output, str) or EXPECTED not in output or
            state.get("bridge_output") != EXPECTED or
            state.get("bridge_full_system") is not True or
            not isinstance(transitions, list) or
            any(type(item) is not int for item in transitions) or
            transitions != EXPECTED_TRANSITIONS or
            type(state.get("bridge_state")) is not int or
            state["bridge_state"] != EXPECTED_TRANSITIONS[-1] or
            state.get("bridge_exited") is not True or
            state.get("ios27_application_tested") is not True or
            state.get("physical_device") is not False or
            state.get("apple_firmware_executed") is not False):
        raise RuntimeError("AArch64 Simulator completion failed: " +
                           json.dumps(state, sort_keys=True))
    return state


def preserve_simulator_logs(udid: str, evidence: Path) -> None:
    code, output = graphics.command(
        ["xcrun", "simctl", "spawn", udid, "log", "show",
         "--style", "compact", "--last", "4m",
         "--predicate", 'process == "AArch64Host"'],
        timeout=60, check=False)
    (evidence / "simulator-unified.log").write_text(
        output, encoding="utf-8", errors="replace")
    (evidence / "simulator-unified.exit").write_text(
        str(code) + "\n", encoding="utf-8")
    reports = Path.home() / "Library/Logs/DiagnosticReports"
    copied = []
    if reports.is_dir():
        for path in reports.glob("AArch64Host*.ips"):
            try:
                shutil.copyfile(path, evidence / path.name)
                copied.append(path.name)
            except OSError:
                pass
    if copied:
        (evidence / "simulator-crash-reports.txt").write_text(
            "\n".join(sorted(copied)) + "\n", encoding="utf-8")


def launched_pid(output: str) -> int | None:
    for token in reversed(output.replace(":", " ").split()):
        if token.isdigit():
            return int(token)
    return None


def run_app(app: Path, runtime: dict, device: dict, evidence: Path,
            report: dict) -> dict:
    udid = graphics.command(
        ["xcrun", "simctl", "create", "OldNewiOS AArch64 host",
         device["identifier"], runtime["identifier"]], timeout=60)[1].strip()
    uuid.UUID(udid)
    report["simulator"] = {
        "udid": udid,
        "runtime": runtime["identifier"],
        "device_type": device["name"],
    }
    documents = None
    cleanup = []
    state = None
    try:
        graphics.command(["xcrun", "simctl", "boot", udid], timeout=90)
        graphics.wait_until_responsive(udid, evidence, report)
        graphics.command(["xcrun", "simctl", "install", udid, app], timeout=120)
        container = graphics.command(
            ["xcrun", "simctl", "get_app_container", udid, BUNDLE, "data"],
            timeout=30)[1].strip()
        documents = Path(container) / "Documents"
        launch_code, launch_output = graphics.command(
            ["xcrun", "simctl", "launch", "--terminate-running-process",
             udid, BUNDLE], timeout=60, check=False)
        (evidence / "simctl-launch.log").write_text(
            launch_output, encoding="utf-8", errors="replace")
        report["simulator"]["launch_exit_code"] = launch_code
        if launch_code:
            raise RuntimeError("simctl launch failed: " + launch_output[-2000:])
        pid = launched_pid(launch_output)
        report["simulator"]["pid"] = pid
        deadline = time.monotonic() + 240
        state_path = documents / "aarch64-host-state.json"
        while time.monotonic() < deadline:
            if state_path.is_file():
                try:
                    state = json.loads(state_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    state = None
            if state is not None:
                if state.get("phase") in ("completed", "failed"):
                    break
            if pid is not None:
                alive_code, _ = graphics.command(
                    ["ps", "-p", str(pid), "-o", "pid="],
                    timeout=10, check=False)
                if alive_code != 0:
                    raise RuntimeError(
                        "AArch64Host exited before writing a terminal state")
            time.sleep(0.25)
        if state is None:
            raise TimeoutError("AArch64 host did not write a completion state")
        if state.get("phase") not in ("completed", "failed"):
            raise TimeoutError("AArch64 host did not finish in 240 seconds")
        validate_state(state)
        report.update(result="pass", guest_code_executed=True,
                      ios27_application_tested=True, host_completion=state)
        return state
    finally:
        if report["simulator"].get("launch_exit_code") is not None:
            try:
                preserve_simulator_logs(udid, evidence)
            except Exception as error:
                cleanup.append({"operation": "preserve-simulator-logs",
                                "error": str(error)})
        if documents:
            for name in ("aarch64-host-state.json", "aarch64-host.log"):
                path = documents / name
                if path.is_file():
                    try:
                        shutil.copyfile(path, evidence / name)
                    except Exception as error:
                        cleanup.append({"operation": "preserve-" + name,
                                        "error": str(error)})
        for operation in (
            ["xcrun", "simctl", "terminate", udid, BUNDLE],
            ["xcrun", "simctl", "shutdown", udid],
            ["xcrun", "simctl", "delete", udid],
        ):
            try:
                graphics.command(operation, timeout=30, check=False)
            except Exception as error:
                cleanup.append({"operation": operation[2],
                                "error": str(error)})
        if cleanup:
            report["cleanup_errors"] = cleanup


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--embed-report", required=True, type=Path)
    parser.add_argument("--work", type=Path,
                        default=Path("build/aarch64-ios-simulator-host"))
    args = parser.parse_args()
    if platform.system() != "Darwin" or platform.machine().lower() not in (
            "arm64", "aarch64"):
        raise SystemExit("Xcode27 Apple arm64 host required")

    work = args.work.resolve()
    evidence = work / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    report = {
        "schema": 1,
        "result": "not-run",
        "scope": "authored AArch64 ROM through embedded full-system QEMU in iOS27 Simulator",
        "guest_code_executed": False,
        "ios27_application_tested": False,
        "physical_device": False,
        "apple_firmware_executed": False,
        "expected_guest_output": EXPECTED,
    }
    try:
        graphics.select_toolchain(evidence)
        embed = json.loads(args.embed_report.read_text(encoding="utf-8"))
        library = Path(embed["output"]["path"]).resolve()
        if not library.is_file() or sha256(library) != embed["output"]["sha256"]:
            raise RuntimeError("Embedded dylib does not match its report")
        report["embed_report_sha256"] = sha256(args.embed_report)
        report["library"] = inspect_dylib(library)

        sdk = graphics.command(
            ["xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"],
            timeout=30)[1].strip()
        sdk_version = graphics.command(
            ["xcrun", "--sdk", "iphonesimulator", "--show-sdk-version"],
            timeout=30)[1].strip()
        toolchain = {
            "sdk_path": sdk,
            "sdk_version": sdk_version,
        }
        clang = graphics.command(
            ["xcrun", "--sdk", "iphonesimulator", "-f", "clang"],
            timeout=30)[1].strip()
        guest = build_guest(work / "guest", compiler=clang)
        rom = work / "guest/firmware-arm64-guest.elf"
        report["guest"] = guest["elf"]
        app = build_app(library, rom, toolchain, work)
        report["app"] = {
            "path": str(app),
            "binary_sha256": sha256(app / "AArch64Host"),
            "library_sha256": sha256(
                app / "Frameworks/libAArch64System.dylib"),
            "rom_sha256": sha256(app / rom.name),
            "host_source_sha256": sha256(
                ROOT / "tests/aarch64_ios_app_driver.m"),
            "bundle_identifier": BUNDLE,
        }
        runtime, device = graphics.available_simulator(evidence)
        run_app(app, runtime, device, evidence, report)
    except BaseException as error:
        report["result"] = "fail"
        report["error"] = type(error).__name__ + ": " + str(error)
        raise
    finally:
        save(evidence / "aarch64-ios-simulator-check.json", report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
