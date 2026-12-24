#!/usr/bin/env python3
"""Relink an iOS SDK 27 AArch64 QEMU build into an embedded dylib.

The input build must already have been configured for an iOS SDK and
aarch64-softmmu. This script never relinks a macOS executable into an iOS
library: it checks the SDK/platform Mach-O header after linking and fails if
the target is wrong. It does not execute the dylib or claim a guest boot.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
from pathlib import PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
EXPORTS = ("qemu_ios_main", "qemu_ios_bind_host_bridge",
           "qemu_ios_jit_regions_ready", "qemu_ios_cancel_jit_start",
           "qemu_ios_guest_started_cpu", "qemu_ios_guest_console_cpu",
           "qemu_ios_guest_serial", "qemu_ios_guest_exit_cpu",
           "onios_aarch64_host_create",
           "onios_aarch64_host_destroy", "onios_aarch64_host_load_elf",
           "onios_aarch64_host_prepare", "onios_aarch64_host_set_jit_ready",
           "onios_aarch64_host_guest_started",
           "onios_aarch64_host_semihost_writec",
           "onios_aarch64_host_guest_exit", "onios_aarch64_host_fail",
           "onios_aarch64_host_state", "onios_aarch64_host_entry",
           "onios_aarch64_host_exit_status", "onios_aarch64_host_error",
           "onios_aarch64_host_full_system",
           "qemu_ios_ui_attach", "qemu_ios_ui_detach",
           "qemu_ios_ui_display_info", "qemu_ios_ui_copy_frame",
           "qemu_ios_ui_touch", "qemu_ios_ui_tablet_touch",
           "qemu_ios_ui_home", "qemu_ios_ui_pause", "qemu_ios_ui_resume",
           "qemu_ios_ui_shutdown")
OToolBuildPlatforms = {
    "MACOS": 1, "IOS": 2, "TVOS": 3, "WATCHOS": 4, "BRIDGEOS": 5,
    "MACCATALYST": 6, "IOSSIMULATOR": 7, "TVOSSIMULATOR": 8,
    "WATCHOSSIMULATOR": 9, "DRIVERKIT": 10, "VISIONOS": 11,
    "VISIONOSSIMULATOR": 12,
}

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def parse_otool_platform(output: str) -> int | None:
    """Accept both numeric and named LC_BUILD_VERSION output from cctools."""
    match = re.search(r"\bplatform\s+([0-9]+|[A-Za-z_]+)\b", output)
    if not match:
        return None
    value = match.group(1).upper()
    if value.isdigit():
        return int(value)
    return OToolBuildPlatforms.get(value)

def run(args, cwd: Path, capture: bool = True) -> str:
    result = subprocess.run([str(x) for x in args], cwd=cwd,
                            capture_output=capture, text=True, check=False)
    if result.returncode:
        raise RuntimeError("command failed: " + shlex.join(map(str, args)) +
                           "\n" + (result.stderr or result.stdout or "")[-5000:])
    return result.stdout if capture else ""

def command_lines(build: Path, target: str) -> list[str]:
    ninja = shutil.which("ninja")
    if not ninja:
        raise RuntimeError("ninja is required")
    text = run([ninja, "-C", build, "-t", "commands", target], build)
    return [line for line in text.splitlines() if line.strip()]

def find_link_command(lines: list[str], target: str) -> str:
    """Return the final compiler-driver command for ``target``.

    ``ninja -t commands`` is topologically ordered, not link-last: for this
    QEMU target post-link commands can follow the linker. Selecting the last
    line therefore selected a post-processing command and made the main object
    undiscoverable. On Darwin Meson makes ``qemu-system-*`` an entitlements
    custom target around the compiler-produced ``*-unsigned`` executable, so
    accept that compiler output as well. Require both an output argument and
    one of those basenames, while excluding compile-only commands.
    """
    output_names = {target, target + "-unsigned"}
    matches = []
    for line in lines:
        try:
            tokens = shlex.split(line)
        except ValueError:
            continue
        if "-c" in tokens:
            continue
        for index, token in enumerate(tokens[:-1]):
            if token == "-o" and Path(tokens[index + 1]).name in output_names:
                matches.append(line)
                break
    if not matches:
        candidates = [line for line in lines if target in line]
        detail = "\n".join(candidates[-8:])[-6000:]
        raise RuntimeError(
            "No compiler-driver link command produces " +
            " or ".join(sorted(output_names)) +
            ("\nRelevant Ninja commands:\n" + detail if detail else
             "\nNinja emitted no command mentioning " + target))
    return matches[-1]

def link_input_targets(build: Path, link: list[str]) -> list[str]:
    """Return Ninja targets for relative object/archive link inputs.

    Building only ``libqemu-aarch64-softmmu.a`` leaves the other archives and
    object bundles from the final executable link unbuilt.  Ninja can produce
    those exact inputs without linking the standalone executable (whose
    embedded hook symbols are intentionally unresolved).
    """
    targets = set()
    for token in link:
        if token.startswith(("-", "@")):
            continue
        posix = PurePosixPath(token)
        if posix.is_absolute() or posix.suffix not in (".o", ".a"):
            continue
        if (build / token).is_file():
            continue
        targets.add(token)
    return sorted(targets)

def ensure_link_inputs(build: Path, link: list[str]) -> list[str]:
    """Build every relative object/archive referenced by the final link."""
    targets = link_input_targets(build, link)
    if targets:
        ninja = shutil.which("ninja")
        if not ninja:
            raise RuntimeError("ninja is required")
        run([ninja, "-C", build, *targets], build)
    missing = link_input_targets(build, link)
    if missing:
        raise RuntimeError(
            "Ninja did not produce final-link inputs: " + ", ".join(missing[:24]) +
            (" ..." if len(missing) > 24 else ""))
    return targets

def is_system_main_object(token: str) -> bool:
    normalized = token.replace("\\", "/")
    return (normalized.endswith("system_main.c.o") or
            normalized.endswith("/system/main.c.o"))

def compile_glue(build: Path, source: Path, compile_line: str, output_dir: Path) -> list[Path]:
    tokens = shlex.split(compile_line)
    if "-c" not in tokens:
        raise RuntimeError("QEMU compile command has no -c: " + compile_line)
    compiler = tokens[0]
    prefix = tokens[:tokens.index("-c")]
    suffix = tokens[tokens.index("-c") + 1:]
    source_arg = next((x for x in suffix if x.endswith("system/main.c")), None)
    if source_arg is None:
        raise RuntimeError("Could not identify system/main.c in compile command")
    output_dir.mkdir(parents=True, exist_ok=True)
    objects = []
    paths = [ROOT / "firmware/engine/aarch64_qemu_entry.c",
             ROOT / "firmware/engine/aarch64_host_bridge.c",
             ROOT / "firmware/engine/aarch64_qemu_ui.c",
             ROOT / "firmware/engine/aarch64_frame_snapshot.c"]
    for path in paths:
        if not path.is_file():
            raise RuntimeError("missing glue source: " + str(path))
        obj = output_dir / (path.stem + ".o")
        args = list(prefix) + ["-c", path, "-o", obj]
        args += ["-I", ROOT / "firmware/engine"]
        run(args, build, capture=True)
        objects.append(obj)
    return objects

def relink(build: Path, source: Path, output: Path) -> dict:
    if platform.system() != "Darwin":
        raise RuntimeError("iOS dylib relink requires an Xcode27 macOS runner")
    lines = command_lines(build, "qemu-system-aarch64")
    link_line = find_link_command(lines, "qemu-system-aarch64")
    link = shlex.split(link_line)
    main = next((x for x in link if is_system_main_object(x)), None)
    if main is None:
        raise RuntimeError(
            "AArch64 link command has no system/main object: " + link_line[-1800:])
    ensured = ensure_link_inputs(build, link)
    compile_line = next((x for x in lines
                         if "system/main.c" in x and " -c " in (" " + x + " ")), None)
    if compile_line is None:
        raise RuntimeError("Could not find system/main.c compile command")
    objects = compile_glue(build, source, compile_line, build / "aarch64-ios-glue")
    replacement = []
    skip = False
    for arg in link:
        if skip:
            skip = False
            continue
        if arg == "-o":
            skip = True
            continue
        if arg == main:
            replacement.extend(map(str, objects))
        elif arg in ("-pie", "-Wl,-pie"):
            continue
        elif arg.startswith("@"):
            continue
        else:
            replacement.append(arg)
    exports = build / "aarch64-ios-exports.txt"
    exports.write_text("".join("_" + name + "\n" for name in EXPORTS), encoding="utf-8")
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    final = replacement + ["-dynamiclib", "-o", output,
                           "-install_name", "@rpath/" + output.name,
                           "-Wl,-undefined,dynamic_lookup",
                           "-Wl,-exported_symbols_list," + str(exports)]
    run(final, build)
    file_output = run(["file", output], build).strip()
    otool = run(["otool", "-l", output], build)
    if "Mach-O" not in file_output or "arm64" not in file_output:
        raise RuntimeError("embedded dylib is not arm64 Mach-O: " + file_output)
    build_platform = parse_otool_platform(otool)
    # cctools versions print either the numeric enum or its platform name.
    if build_platform not in (2, 7):
        raise RuntimeError(
            "embedded dylib is not marked for iOS/iOS Simulator: " +
            (str(build_platform) if build_platform is not None else "no platform load command"))
    build_version = re.search(
        r"\bminos\s+([0-9]+(?:\.[0-9]+){0,2})\s+sdk\s+([0-9]+(?:\.[0-9]+){0,2})",
        otool,
    )
    if not build_version:
        raise RuntimeError("embedded dylib has no readable iOS deployment target/SDK")
    minimum_ios, sdk_version = build_version.groups()
    nm = run(["xcrun", "nm", "-gU", output], build)
    defined = {line.split()[-1] for line in nm.splitlines() if line.split()}
    missing_exports = [name for name in EXPORTS if "_" + name not in defined]
    if missing_exports:
        raise RuntimeError(
            "embedded dylib is missing host exports: " +
            ", ".join(missing_exports))
    report = {
        "schema": 1,
        "status": "iOS AArch64 dylib linked; guest not executed",
        "source": str(source), "build": str(build),
        "output": {"path": str(output), "sha256": sha(output), "size": output.stat().st_size,
                   "file": file_output},
        "macho": {"platform": build_platform,
                  "minimum_ios": minimum_ios, "sdk": sdk_version,
                  "filetype": "MH_DYLIB"},
        "system_main_object": main,
        "ensured_link_inputs": ensured,
        "glue_objects": [str(path) for path in objects],
        "exports": EXPORTS,
        "exports_verified": list(EXPORTS),
        "guest_execution": False,
        "ios_boot": False,
        "host_tcg_jit": True,
        "guest_aot": False,
        "next_boundary": "embed this dylib in an iOS 16-27 app and run the authored ROM through qemu_ios_main",
    }
    (output.parent / "aarch64-ios-embed.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, required=True)
    p.add_argument("--qemu-source", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    print(json.dumps(relink(a.build.resolve(), a.qemu_source.resolve(), a.output), indent=2))
