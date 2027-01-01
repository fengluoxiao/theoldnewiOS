#!/usr/bin/env python3
"""Run the pinned Andarium host adapter against a dev-authored loader on iOS 27 Simulator.

This exercises the real ObjC++ adapter and native MTKView, not Android or Apple
guest firmware. Nothing here creates an IPA, signs for a phone, fetches a guest,
or changes the product build. Work and evidence directories must be new.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import time
import uuid

if __package__:
    from . import graphics_check as graphics
else:
    import graphics_check as graphics

ROOT = Path(__file__).resolve().parents[2]
UPSTREAM_COMMIT = "68f954512524ad797966eaffb8b9eb6517384f74"
BUNDLE = "com.fengluoxiao.oldnewios.andarium-loader-fixture"
APP = "AndariumLoaderFixture.app"
EXECUTABLE = "AndariumLoaderFixture"
MIN_OS = "27.0"
STATE_NAME = "andarium-fixture-state.json"
COMMAND_NAME = "andarium-fixture-command.json"
NONCE_ENV = "ONF_ANDARIUM_FIXTURE_NONCE"
SCREENSHOT_ATTEMPTS = 5
SCREENSHOT_TIMEOUT_SECONDS = 45
SIMCTL_RETRY_DELAY_SECONDS = 1
UPSTREAM_FILES = (
    Path("GuestHost/Sources/KernariumRuntimeLoader.h"),
    Path("Kernarium/Runtime/KernariumRuntime.h"),
)
SOURCES = (
    Path("firmware/ios/AndariumRuntime.mm"),
    Path("firmware/ios/HostBatteryStatus.h"),
    Path("firmware/ios/HostRuntimeStatus.h"),
    Path("tests/firmware-andarium-battery-fixture.h"),
    Path("tests/firmware-andarium-metal-fixture.h"),
    Path("tests/firmware-andarium-status-fixture.h"),
    Path("tests/firmware-andarium-simulator-fixture.mm"),
    Path("tests/firmware-frame-screenshot.c"),
    Path("scripts/firmware/andarium_simulator_fixture.py"),
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def new_directory(path: Path, parent: Path) -> Path:
    destination = path.resolve()
    root = parent.resolve(strict=True)
    if not root.is_dir() or destination == root or not destination.is_relative_to(root):
        raise ValueError(f"Output must be a new child of {root}")
    if destination.exists():
        raise ValueError(f"Output already exists; choose a new directory: {destination}")
    destination.mkdir(parents=True)
    return destination


def checked(args: list, *, timeout: int, log: Path, env: dict | None = None) -> str:
    code, output = graphics.command(args, timeout=timeout, check=False, env=env)
    log.write_text(output, encoding="utf-8", errors="replace")
    if code:
        raise RuntimeError(f"Command exited {code}; see {log}:\n{output[-5000:]}")
    return output


def simctl_command(args: list, *, timeout: int, attempts: int = 1, check: bool = True,
                   env: dict | None = None, log: Path | None = None) -> tuple[int, str]:
    if attempts < 1:
        raise ValueError("simctl_command requires at least one attempt")
    command = ["xcrun", "simctl", *map(str, args)]
    records = []
    for attempt in range(1, attempts + 1):
        code, output, timed_out, total_bytes = graphics.bounded_command(
            command, timeout=timeout, env=env)
        records.append(
            f"Attempt {attempt}: exit={code}, timed_out={timed_out}, "
            f"bytes={total_bytes}\n{output}")
        if timed_out:
            if attempt < attempts:
                time.sleep(SIMCTL_RETRY_DELAY_SECONDS)
                continue
            break
        if check and code:
            if attempt < attempts:
                time.sleep(SIMCTL_RETRY_DELAY_SECONDS)
                continue
            break
        if log is not None:
            log.write_text("\n".join(records), encoding="utf-8", errors="replace")
        return code, output
    if log is not None:
        log.write_text("\n".join(records), encoding="utf-8", errors="replace")
    reason = "timed out" if timed_out else f"exited {code}"
    detail = f"see {log}" if log is not None else output[-5000:]
    raise RuntimeError(
        f"simctl {' '.join(map(str, args))} {reason} after {attempts} attempt(s): {detail}")


def wait_responsive(udid: str, evidence: Path, report: dict) -> None:
    # graphics_check annotates a nested simulator record on both success and
    # failure. Keep the same live report used by run(), including the identity
    # of this newly-created Simulator, so diagnostics cannot mask the result.
    report.setdefault("simulator", {}).setdefault("udid", udid)
    graphics.wait_until_responsive(udid, evidence, report, timeout=360)


def header_sources(source: Path) -> tuple[Path, dict[Path, Path]]:
    source = source.resolve(strict=True)
    if source.name != "Sources" or source.parent.name != "GuestHost":
        raise ValueError("--loader-source must be Kernarium/GuestHost/Sources")
    repository = source.parent.parent.resolve(strict=True)
    return repository, {
        UPSTREAM_FILES[0]: source / "KernariumRuntimeLoader.h",
        UPSTREAM_FILES[1]: repository / UPSTREAM_FILES[1],
    }


def stage_loader(work: Path, source: Path) -> dict:
    repository, inputs = header_sources(source)
    head = subprocess.run(["git", "-C", str(repository), "rev-parse", "HEAD"],
                          capture_output=True, text=True, timeout=20,
                          check=True).stdout.strip()
    if head != UPSTREAM_COMMIT:
        raise ValueError("Use the public Kernarium source checkout at the exact pinned commit")
    staged = work / "kernarium"
    staged.mkdir()
    records = []
    for relative in UPSTREAM_FILES:
        original = inputs[relative]
        real = original.resolve(strict=True)
        if not original.is_file() or original.is_symlink() or not real.is_file():
            raise ValueError(f"Unexpected upstream header object: {relative}")
        target = staged / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(real, target)
        if digest(real) != digest(target):
            raise RuntimeError(f"Copied header digest mismatch: {relative}")
        records.append({"path": relative.as_posix(), "sha256": digest(target),
                        "bytes": target.stat().st_size})
    return {"commit": head, "loader_header": records[0], "runtime_header": records[1],
            "include": str(staged / "GuestHost/Sources")}


def build_app(work: Path, headers: dict, sdk: str, clangxx: str) -> Path:
    app = work / APP
    framework_dir = app / "Frameworks"
    release_dir = app / "AuthoredRelease"
    framework_dir.mkdir(parents=True)
    release_dir.mkdir()
    marker = release_dir / "sentinel.txt"
    marker.write_text("OldNewFirmware authored release sentinel\n", encoding="utf-8")
    source = ROOT / "firmware/ios/AndariumRuntime.mm"
    fixture = ROOT / "tests/firmware-andarium-simulator-fixture.mm"
    binary = app / EXECUTABLE
    args = [
        clangxx, "-target", "arm64-apple-ios27.0-simulator", "-isysroot", sdk,
        "-std=gnu++20", "-O1", "-g", "-fobjc-arc", "-fblocks", "-fmodules",
        "-Wall", "-Wextra", "-Werror=objc-method-access",
        "-Werror=incompatible-pointer-types", "-Werror=implicit-function-declaration",
        "-DONF_ANDARIUM_SIMULATOR_FIXTURE=1", "-Ifirmware/ios",
        "-I", headers["include"], str(source), str(fixture),
        "-Wl,-rpath,@executable_path/Frameworks",
        "-framework", "UIKit", "-framework", "Foundation",
        "-framework", "CoreFoundation", "-framework", "CoreGraphics",
        "-framework", "Metal", "-framework", "MetalKit", "-framework", "QuartzCore",
        "-o", str(binary),
    ]
    checked(args, timeout=180, log=work / "simulator-compile.log")
    _, sdk_version = graphics.command(["xcrun", "--sdk", "iphonesimulator",
                                       "--show-sdk-version"], timeout=20)
    bundle_info = {
        "CFBundleDevelopmentRegion": "en", "CFBundleExecutable": EXECUTABLE,
        "CFBundleIdentifier": BUNDLE, "CFBundleName": EXECUTABLE,
        "CFBundlePackageType": "APPL", "CFBundleVersion": "1",
        "CFBundleShortVersionString": "1.0", "LSRequiresIPhoneOS": True,
        "MinimumOSVersion": MIN_OS, "UIDeviceFamily": [1],
        "DTPlatformName": "iphonesimulator", "DTSDKName": "iphonesimulator" + sdk_version.strip(),
        "CFBundleSupportedPlatforms": ["iPhoneSimulator"],
        "UISupportedInterfaceOrientations": ["UIInterfaceOrientationPortrait"],
        "UIApplicationSceneManifest": {
            "UIApplicationSupportsMultipleScenes": False,
            "UISceneConfigurations": {
                "UIWindowSceneSessionRoleApplication": [{
                    "UISceneConfigurationName": "AndariumLoaderFixture",
                    "UISceneDelegateClassName": "AndariumFixtureScene",
                }],
            },
        },
    }
    with (app / "Info.plist").open("wb") as stream:
        plistlib.dump(bundle_info, stream, fmt=plistlib.FMT_BINARY)
    checked(["xcrun", "vtool", "-show-build", binary], timeout=25,
            log=work / "simulator-macho-platform.log")
    checked(["codesign", "--force", "--sign", "-", app], timeout=45,
            log=work / "simulator-codesign.log")
    checked(["codesign", "--verify", "--deep", "--strict", app], timeout=30,
            log=work / "simulator-codesign-verify.log")
    return app


def read_state(documents: Path, token: str) -> dict:
    try:
        state = json.loads((documents / STATE_NAME).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return state if isinstance(state, dict) and state.get("nonce") == token else {}


def wait_state(documents: Path, token: str, phase: str, deadline: float,
               pid: int | None) -> dict:
    while time.monotonic() < deadline:
        state = read_state(documents, token)
        if state.get("phase") in ("failed", "completed"):
            return state
        if state.get("phase") == phase:
            return state
        if pid:
            code, _ = graphics.command(["ps", "-p", str(pid), "-o", "pid="],
                                       timeout=8, check=False)
            if code:
                raise RuntimeError("Fixture app exited before its state hand-off")
        time.sleep(0.1)
    raise TimeoutError(f"Timed out waiting for fixture phase {phase}")


def command_file(documents: Path, token: str, operation: str) -> None:
    path = documents / COMMAND_NAME
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"nonce": token, "operation": operation}) + "\n",
                         encoding="utf-8")
    temporary.replace(path)


def launch_fixture(udid: str, token: str, evidence: Path) -> str:
    environment = dict(graphics.COMMAND_ENV or os.environ)
    environment["SIMCTL_CHILD_" + NONCE_ENV] = token
    return simctl_command(
        ["launch", "--terminate-running-process", udid, BUNDLE],
        timeout=90, attempts=2, env=environment, log=evidence / "simctl-launch.log")[1]


def screenshot(udid: str, expected: tuple[int, int, int], suffix: str,
               evidence: Path, verifier: Path) -> dict:
    image = evidence / f"{suffix}.png"
    command_log = evidence / f"{suffix}-simctl.log"
    logs = []
    # A command buffer can complete before the Simulator compositor publishes
    # that frame. The bridge stays at this phase while the independent capture
    # catches up; every accepted capture must still pass the same pixel oracle.
    # simctl can also hang on exit after writing a fresh PNG, so retain that
    # file as evidence and let the independent oracle decide whether it is valid.
    for attempt in range(1, SCREENSHOT_ATTEMPTS + 1):
        image.unlink(missing_ok=True)
        timed_out = False
        try:
            capture, captured, timed_out, _ = graphics.bounded_command(
                ["xcrun", "simctl", "io", udid, "screenshot", "--type=png", image],
                timeout=SCREENSHOT_TIMEOUT_SECONDS)
            logs.append(
                f"Capture {attempt} exited {capture}, timed_out={timed_out}: {captured}")
        except subprocess.TimeoutExpired as error:
            timed_out = True
            captured = error.output or ""
            if isinstance(captured, bytes):
                captured = captured.decode("utf-8", errors="replace")
            logs.append(
                f"Capture {attempt} timed out after {SCREENSHOT_TIMEOUT_SECONDS}s: {captured}")
        fresh_image = image.is_file() and image.stat().st_size >= 32
        if timed_out and fresh_image:
            logs.append(
                f"Capture {attempt} wrote {image.stat().st_size} bytes before timeout; "
                "running the pixel oracle")
        if (not timed_out and not capture) or (timed_out and fresh_image):
            code, output = graphics.command([verifier, image, *(str(value) for value in expected)],
                                            timeout=10, check=False)
            logs.append(f"Oracle {attempt} exited {code}: {output}")
            (evidence / f"{suffix}-pixel-check.json").write_text(output, encoding="utf-8")
            if not code:
                command_log.write_text("\n".join(logs), encoding="utf-8")
                return {"image": image.name, "sha256": digest(image),
                        "rgb": list(expected), "pixel_oracle": json.loads(output),
                        "capture_timed_out": timed_out, "capture_attempt": attempt}
        if attempt < SCREENSHOT_ATTEMPTS:
            time.sleep(0.25)
    command_log.write_text("\n".join(logs), encoding="utf-8")
    raise RuntimeError(
        f"Actual Simulator screenshot did not contain {expected} after "
        f"{SCREENSHOT_ATTEMPTS} attempts; see {command_log}")


def validate_host_observations(state: dict) -> None:
    if state.get("host_status_contract_passed") is not True:
        raise RuntimeError("Missing host status classification evidence")
    battery = state.get("battery")
    if not isinstance(battery, dict):
        raise RuntimeError("Missing host battery evidence")
    percent = battery.get("level_percent")
    contract = battery.get("normalization_contract")
    if (battery.get("physical_device") is not False or
            battery.get("host_to_guest_sync_verified") is not False or
            battery.get("monitoring_enabled_restored") is not True or
            "level_percent" not in battery or
            (percent is not None and (type(percent) is not int or not 0 <= percent <= 100)) or
            battery.get("charge_state") not in ("unknown", "unplugged", "charging", "full") or
            not isinstance(contract, dict) or contract.get("passed") is not True or
            contract.get("level_cases") != 6 or contract.get("state_cases") != 5):
        raise RuntimeError("Invalid host battery evidence: " + json.dumps(battery, sort_keys=True))

    metal = state.get("metal_readback")
    if (not isinstance(metal, dict) or metal.get("guest_vgpu_verified") is not False or
            metal.get("command_completed") is not True or
            not isinstance(metal.get("device"), str) or not metal["device"] or
            metal.get("words_expected") != 64 or metal.get("words_matched") != 64):
        raise RuntimeError("Missing or invalid Simulator Metal readback: " + json.dumps(metal, sort_keys=True))


def validate(state: dict, token: str, screens: list[dict]) -> None:
    events = state.get("events")
    if (state.get("schema") != 1 or state.get("test") != "authored-andarium-loader-ios27-simulator" or
            state.get("phase") != "completed" or state.get("nonce") != token or
            state.get("physical_device") is not False or
            state.get("android_boot_verified") is not False or state.get("apple_guest_boot_verified") is not False or
            state.get("production_factory_refused_simulator") is not True or
            state.get("cancelled_before_start") is not True or state.get("overlap_rejected") is not True or
            state.get("forced_stop_status") != -81 or state.get("stop_callbacks") != 1 or
            state.get("view_detached_after_stop") is not True or
            state.get("restart_rejected_after_failure") is not True or
            state.get("isolated_data_written") is not True or state.get("bundle_sentinel_preserved") is not True or
            not isinstance(screens, list) or len(screens) != 2 or
            any(screen["pixel_oracle"].get("passed") is not True for screen in screens) or
            not isinstance(events, list) or len(events) < 9):
        raise RuntimeError("Native fixture completion failed: " + json.dumps(state, sort_keys=True))
    # The authored loader returns a forced-stop status, so the production
    # adapter must report FAILED rather than disguising it as a clean exit.
    expected_states = [1, 3, 5]
    if state.get("states") != expected_states:
        raise RuntimeError(f"Unexpected main-adapter state sequence: {state.get('states')}")
    validate_host_observations(state)
    indexes: dict[str, int] = {}
    for index, event in enumerate(events):
        if isinstance(event, str) and event in ("select", "run", "frame-1", "frame-2", "sync", "stop", "run-return"):
            if event in indexes:
                raise RuntimeError(f"Duplicate lifecycle callback: {event}")
            indexes[event] = index
    touch_begin = next((i for i, row in enumerate(events)
                        if isinstance(row, str) and row.startswith("touch:0:") and row.endswith(":1")), -1)
    touch_end = next((i for i, row in enumerate(events)
                      if isinstance(row, str) and row.startswith("touch:0:") and row.endswith(":0")), -1)
    if (len(indexes) != 7 or touch_begin < 0 or touch_end <= touch_begin or
            not (indexes["select"] < indexes["run"] < indexes["frame-1"] < touch_begin <
                 touch_end < indexes["frame-2"] < indexes["sync"] < indexes["stop"] < indexes["run-return"]) or
            any(isinstance(row, str) and row.startswith("unexpected-") for row in events) or
            events[touch_begin] != "touch:0:8192:24575:1" or
            events[touch_begin + 1] != "touch:0:16384:16384:1" or
            events[touch_end] != "touch:0:24575:8192:0" or "cancel:1" not in events or
            any(len(screen["sha256"]) != 64 for screen in screens)):
        raise RuntimeError("Missing or out-of-order authored loader evidence: " + json.dumps(events))


def run(app: Path, runtime: dict, device: dict, evidence: Path, verifier: Path,
        deadline_seconds: int) -> dict:
    token = str(uuid.uuid4())
    udid = simctl_command(
        ["create", "Andarium adapter fixture", device["identifier"], runtime["identifier"]],
        timeout=90)[1].strip()
    uuid.UUID(udid)
    report: dict = {
        "schema": 1, "scope": "pinned native host adapter against an authored loader and Metal fixture",
        "andarium_runtime_or_android_boot": False, "apple_firmware_or_guest_boot": False,
        "physical_device": False, "ipa_created": False,
        "simulator": {"udid": udid, "runtime": runtime["identifier"], "device_type": device["name"]},
        "screenshots": [],
    }
    documents = None
    try:
        simctl_command(["boot", udid], timeout=120, attempts=2)
        wait_responsive(udid, evidence, report)
        simctl_command(["install", udid, app], timeout=120, attempts=2)
        container = Path(simctl_command(
            ["get_app_container", udid, BUNDLE, "data"],
            timeout=90, attempts=3)[1].strip())
        documents = container / "Documents"
        launch_output = launch_fixture(udid, token, evidence)
        report["simulator"]["launch"] = launch_output.strip()
        pid = None
        for value in reversed(launch_output.replace(":", " ").split()):
            if value.isdigit():
                pid = int(value)
                break
        state = wait_state(documents, token, "first-frame", time.monotonic() + deadline_seconds, pid)
        if state.get("phase") != "first-frame":
            raise RuntimeError("Fixture ended before its first native frame: " + json.dumps(state))
        report["screenshots"].append(screenshot(udid, (255, 0, 0), "adapter-first-metal-frame",
                                                evidence, verifier))
        command_file(documents, token, "touch")
        state = wait_state(documents, token, "touch-frame", time.monotonic() + 30, pid)
        if state.get("phase") != "touch-frame":
            raise RuntimeError("Fixture failed between native frames: " + json.dumps(state))
        report["screenshots"].append(screenshot(udid, (0, 255, 0), "adapter-touch-changed-frame",
                                                evidence, verifier))
        command_file(documents, token, "stop")
        state = wait_state(documents, token, "completed", time.monotonic() + 30, pid)
        if state.get("phase") != "completed":
            raise RuntimeError("Fixture did not complete stop and teardown: " + json.dumps(state))
        validate(state, token, report["screenshots"])
        report.update(result="pass", fixture_state=state)
        (evidence / "andarium-simulator-fixture-state.json").write_text(
            json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return report
    except Exception as error:
        report.update(result="failed", error=f"{type(error).__name__}: {error}")
        if documents is not None:
            report["fixture_state"] = read_state(documents, token)
        try:
            graphics.collect_simulator_failure_diagnostics(udid, evidence, report)
        except Exception as diagnostic_error:
            report["simulator_log_error"] = str(diagnostic_error)
        try:
            (evidence / "andarium-simulator-failure.json").write_text(
                json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        except OSError:
            pass  # Keep the original error in the workflow log and main receipt.
        raise
    finally:
        for operation in (("terminate", ["terminate", udid, BUNDLE]),
                          ("shutdown", ["shutdown", udid]),
                          ("delete", ["delete", udid])):
            try:
                simctl_command(operation[1], timeout=30, check=False)
            except Exception as error:
                report.setdefault("cleanup_errors", []).append({"operation": operation[0], "error": str(error)})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loader-source", type=Path, required=True,
                        help="GuestHost/Sources in Kernarium at the pinned public commit")
    parser.add_argument("--work", type=Path, required=True,
                        help="new temporary Simulator build directory")
    parser.add_argument("--evidence", type=Path, required=True,
                        help="new evidence directory, outside the app/work directories")
    parser.add_argument("--deadline", type=int, default=120)
    args = parser.parse_args()
    if platform.system() != "Darwin" or platform.machine().lower() not in ("arm64", "aarch64"):
        raise SystemExit("An Apple Silicon Xcode 27 host is required for native iOS 27 Simulator execution.")
    if args.deadline < 20 or args.deadline > 600:
        parser.error("--deadline must be between 20 and 600 seconds")
    evidence = new_directory(args.evidence, args.evidence.parent)
    work = new_directory(args.work, args.work.parent)
    (evidence / "source-inventory.json").write_text(
        json.dumps({path.as_posix(): digest(ROOT / path) for path in SOURCES}, indent=2) + "\n",
        encoding="utf-8")
    receipt: dict = {
        "schema": 1, "result": "running", "ios_target": MIN_OS,
        "scope": "authored loader lifecycle, host status classification, and host Metal/UIDevice checks; no real guest runtime, signing profile, or IPA",
        "claims": {"andarium_booted": False, "android_booted": False,
                   "apple_firmware_booted": False, "physical_device_tested": False,
                   "ipa_created": False, "memory_entitlement_tested": False,
                   "guest_vgpu_verified": False, "guest_battery_sync_verified": False},
    }
    save = lambda: (evidence / "andarium-simulator-fixture-receipt.json").write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    save()
    try:
        header = stage_loader(work, args.loader_source)
        receipt["upstream_header_pin"] = {"commit": header["commit"],
                                              "loader_header": header["loader_header"],
                                              "runtime_header": header["runtime_header"]}
        (evidence / "upstream-headers.json").write_text(json.dumps(header, indent=2) + "\n",
                                                         encoding="utf-8")
        save()
        toolchain = graphics.select_toolchain(evidence)
        runtime, device = graphics.available_simulator(evidence)
        sdk = graphics.command(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"],
                               timeout=30)[1].strip()
        clangxx = graphics.command(["xcrun", "--sdk", "iphonesimulator", "-f", "clang++"],
                                  timeout=30)[1].strip()
        verifier = work / "frame-screenshot-check"
        checked(["xcrun", "--sdk", "macosx", "clang", "-std=c11", "-O2", "-Wall", "-Wextra",
                 "-Werror", ROOT / "tests/firmware-frame-screenshot.c", "-framework", "ImageIO",
                 "-framework", "CoreGraphics", "-framework", "CoreFoundation", "-o", verifier],
                timeout=120, log=work / "screenshot-verifier-compile.log")
        app = build_app(work, header, sdk, clangxx)
        receipt.update(toolchain=toolchain["selected"], simulator_runtime=runtime,
                       simulator_device_type=device, app_bundle=APP,
                       app_executable_sha256=digest(app / EXECUTABLE),
                       fixture_source_sha256=digest(ROOT / "tests/firmware-andarium-simulator-fixture.mm"))
        save()
        receipt["execution"] = run(app, runtime, device, evidence, verifier, args.deadline)
        receipt["result"] = "pass"
        (evidence / "xcode27-simulator-fixture-result.md").write_text(
            "# Xcode 27 authored Andarium adapter fixture\n\n"
            "The pinned `ONFAndariumRuntime` Objective-C++ host adapter ran in an iOS 27 Simulator "
            "against a development-authored, in-process loader and Metal renderer. The independent "
            "`simctl` screenshots and pixel oracle prove two native-view frames; injected touch caused "
            "the green frame. Start, cancellation, instance exclusion, synchronous data-sync result, "
            "stop and callback/close ordering are in `andarium-simulator-fixture-receipt.json`.\n\n"
            "The fixture also checked 64 host Metal compute output words and recorded the Simulator's "
            "UIDevice battery reading. Neither check verifies guest vGPU or guest battery sync. "
            "The status contract checks classification only; it does not run device JIT.\n\n"
            "The fixture did not run Andarium, Android, an iOS guest or any firmware. It did not use "
            "Apple restore authorization, grant or test memory entitlements, create an IPA, or test a "
            "physical device. This is host-adapter evidence only.\n",
            encoding="utf-8")
    except Exception as error:
        receipt["result"] = "failed"
        receipt["error"] = f"{type(error).__name__}: {error}"
        save()
        raise
    save()
    print(json.dumps(receipt["execution"], indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
