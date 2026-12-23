#!/usr/bin/env python3
"""Cross-build the minimal AArch64 QEMU core for the iPhoneOS27 SDK.

This is the device-side counterpart to the standalone macOS target. It builds
only the minimal ARM virt machine and an iOS AArch64 archive/dylib; it does not
load Apple firmware or boot XNU. The resulting dylib is eligible for an IPA
only after the host app runs the authored ROM successfully.
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
from pathlib import Path
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
DEVICE_TARGET = "arm64-apple-ios16.0"
SIMULATOR_TARGET = "arm64-apple-ios16.0-simulator"
TARGET = DEVICE_TARGET
MODERN_QEMU_LOCK = json.loads((ROOT / "firmware/sources.json").read_text(encoding="utf-8"))["modern_aarch64_qemu"]
MODERN_QEMU_REPOSITORY = MODERN_QEMU_LOCK["repository"]
MODERN_QEMU_COMMIT = MODERN_QEMU_LOCK["commit"]
VRESEARCH_DEVICE_CONFIG = Path(__file__).with_name("vresearch101.devices.mak").read_text(encoding="utf-8")

def run(args, cwd: Path, env: dict | None = None, capture: bool = True) -> str:
    result = subprocess.run([str(x) for x in args], cwd=cwd, env=env,
                            capture_output=capture, text=True, check=False)
    if result.returncode:
        raise RuntimeError("command failed: " + shlex.join(map(str, args)) +
                           "\n" + (result.stderr or result.stdout or "")[-6000:])
    return result.stdout if capture else ""

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def verify_native_tcg_config(build_dir: Path) -> dict:
    """Check the actual configured iOS engine, not just its configure arguments."""
    host_config = build_dir / "config-host.h"
    target_config = build_dir / "aarch64-softmmu-config-target.h"
    def definitions(path: Path) -> set[str]:
        enabled = set()
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.match(
                r"^[ \t]*#[ \t]*define[ \t]+(CONFIG_\w+)(?:[ \t]+([^ \t/]+))?",
                line,
            )
            # Meson emits enabled booleans as a bare define or value 1; a
            # generated '#define CONFIG_* 0' is explicitly disabled.
            if match and match.group(2) in (None, "1"):
                enabled.add(match.group(1))
        return enabled

    host = definitions(host_config)
    target = definitions(target_config)
    if "CONFIG_TCG" not in host:
        raise RuntimeError("The configured iOS AArch64 build has no TCG support")
    unexpected = (host | target) & {
        "CONFIG_HVF", "CONFIG_TCG_INTERPRETER", "CONFIG_TCG_THREADED_INTERPRETER",
    }
    if unexpected:
        raise RuntimeError("The iOS AArch64 engine requires native TCG JIT; incompatible: "
                           + ", ".join(sorted(unexpected)))
    return {
        "backend": "tcg-jit",
        "scope": "generated build configuration only",
        "host_config_sha256": sha(host_config),
        "target_config_sha256": sha(target_config),
    }

def _device_helpers():
    # Reuse the reviewed dependency recipes from the Simulator builder, changing
    # only the SDK and OpenSSL target. The source text is checked into this
    # repository; this avoids maintaining a second unreviewed dependency graph.
    sys.path.insert(0, str(ROOT / "scripts/firmware"))
    import simulator_engine as se
    se.TARGET = TARGET
    namespace = dict(se.__dict__)
    namespace["TARGET"] = TARGET
    tool_src = inspect.getsource(se._toolchain)
    tool_src = tool_src.replace("def _toolchain(", "def _toolchain_device(")
    tool_src = tool_src.replace("iphonesimulator", "iphoneos")
    exec(tool_src, namespace)
    dep_src = inspect.getsource(se._build_dependencies)
    dep_src = dep_src.replace("iossimulator-arm64-xcrun", "ios64-xcrun")
    exec(dep_src, namespace)
    def device_macho_object(data: bytes, label: str) -> dict:
        import struct
        if len(data) < 32 or struct.unpack_from('<I', data)[0] != 0xfeedfacf:
            raise RuntimeError('Expected a thin 64-bit Mach-O object: ' + label)
        _, cpu, _, filetype, count, command_bytes, _, _ = struct.unpack_from('<8I', data)
        if cpu != 0x0100000c or filetype not in (1, 6):
            raise RuntimeError('Expected arm64 relocatable/dylib input: ' + label)
        cursor, platforms = 32, []
        for _ in range(count):
            command, size = struct.unpack_from('<II', data, cursor)
            if size < 8 or cursor + size > 32 + command_bytes:
                raise RuntimeError('Invalid Mach-O command size: ' + label)
            if command == 0x32:
                platforms.append(struct.unpack_from('<I', data, cursor + 8)[0])
            cursor += size
        if platforms != [2]:
            raise RuntimeError('Expected only iOS device platform 2: ' + label + ' ' + repr(platforms))
        return {'architecture': 'arm64', 'platform': 2, 'object_count': 1}
    namespace['_macho_object'] = device_macho_object
    se._macho_object = device_macho_object
    return se, namespace["_toolchain_device"], namespace["_build_dependencies"]

def _simulator_helpers():
    sys.path.insert(0, str(ROOT / "scripts/firmware"))
    import simulator_engine as se
    return se, se._toolchain, se._build_dependencies

def patch_ios_gles_headers(source: Path, evidence: Path) -> dict:
    renderer = source / "hw/arm/gles-host.c"
    if not renderer.is_file():
        report = {
            "schema": 1,
            "source": str(renderer),
            "skipped": True,
            "reason": "vresearch101 uses Apple GFX/PGDevice; no generic GLES host source exists in this QEMU fork",
            "guest_gpu_bridge_ready": False,
        }
        (evidence / "ios-gles-headers-patch.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8")
        return report
    text = renderer.read_text(encoding="utf-8")
    original = '''#else
#include <OpenGLES/ES1/gl.h>
#include <OpenGLES/ES1/glext.h>
#endif'''
    replacement = '''#else
#include <OpenGLES/ES1/gl.h>
#include <OpenGLES/ES1/glext.h>
/* The shared renderer validates ES2/ES3 enums and entry points even when
 * the active guest context is ES1. Apple's SDK keeps those declarations in
 * the versioned headers instead of the generic GLES headers. */
#include <OpenGLES/ES2/gl.h>
#include <OpenGLES/ES2/glext.h>
#include <OpenGLES/ES3/gl.h>
#include <OpenGLES/ES3/glext.h>
#ifndef GL_UNSIGNED_SHORT_4_4_4_4_REV
#define GL_UNSIGNED_SHORT_4_4_4_4_REV 0x8365
#endif
#ifndef GL_UNSIGNED_SHORT_1_5_5_5_REV
#define GL_UNSIGNED_SHORT_1_5_5_5_REV 0x8366
#endif
#ifndef GL_UNSIGNED_INT_8_8_8_8
#define GL_UNSIGNED_INT_8_8_8_8 0x8035
#endif
#ifndef GL_UNSIGNED_INT_8_8_8_8_REV
#define GL_UNSIGNED_INT_8_8_8_8_REV 0x8367
#endif
static void gles_eagl_clip_plane(GLenum plane, const double equation[4])
{
    const GLfloat values[4] = {
        equation[0], equation[1], equation[2], equation[3],
    };
    glClipPlanef(plane, values);
}
#define glClipPlane(plane, equation) \
    gles_eagl_clip_plane((plane), (equation))
#endif'''
    if text.count(original) != 1:
        raise RuntimeError(
            "Expected one iOS ES1 include block in hw/arm/gles-host.c, found " +
            str(text.count(original)))
    renderer.write_text(text.replace(original, replacement), encoding="utf-8")
    report = {
        "schema": 1,
        "source": str(renderer),
        "headers": [
            "OpenGLES/ES1/gl.h", "OpenGLES/ES1/glext.h",
            "OpenGLES/ES2/gl.h", "OpenGLES/ES2/glext.h",
            "OpenGLES/ES3/gl.h", "OpenGLES/ES3/glext.h",
        ],
        "reason": "shared ES1/ES2/ES3 renderer needs Apple versioned GLES declarations",
    }
    (evidence / "ios-gles-headers-patch.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report

def patch_embedded_semihost_exit(source: Path, evidence: Path) -> dict:
    # 1. Mark RUNNING at the real TCG execution boundary, immediately before
    #    the first translated guest block is entered.
    cpu_exec = source / "accel/tcg/cpu-exec.c"
    cpu_text = cpu_exec.read_text(encoding="utf-8")
    cpu_include = '#include "internal-common.h"\n'
    cpu_include_replacement = (
        cpu_include +
        '\n/* iOS27 embedded-host observation hook; weak for standalone QEMU. */\n'
        'extern void qemu_ios_guest_started_cpu(CPUState *cpu, uint64_t pc) '
        '__attribute__((weak_import));\n')
    cpu_call = (
        "    qemu_thread_jit_execute();\n"
        "    ret = tcg_qemu_tb_exec(cpu_env(cpu), tb_ptr);\n")
    cpu_call_replacement = (
        "    qemu_thread_jit_execute();\n"
        "    if (qemu_ios_guest_started_cpu) {\n"
        "        qemu_ios_guest_started_cpu(cpu, (uint64_t)log_pc(cpu, itb));\n"
        "    }\n"
        "    ret = tcg_qemu_tb_exec(cpu_env(cpu), tb_ptr);\n")
    if cpu_text.count(cpu_include) != 1 or cpu_text.count(cpu_call) != 1:
        raise RuntimeError(
            "Expected one TCG execution hook point; include=%d call=%d" %
            (cpu_text.count(cpu_include), cpu_text.count(cpu_call)))
    cpu_exec.write_text(
        cpu_text.replace(cpu_include, cpu_include_replacement, 1)
                .replace(cpu_call, cpu_call_replacement, 1),
        encoding="utf-8")

    # 2. Route every semihost console write (WRITEC, WRITE0 and fd 1/2 WRITE)
    #    through one callback at QEMU's common console_write() path.
    syscalls = source / "semihosting/syscalls.c"
    syscalls_text = syscalls.read_text(encoding="utf-8")
    syscalls_include = '#include "semihosting/syscalls.h"\n'
    syscalls_include_replacement = (
        syscalls_include +
        '\n/* iOS27 embedded-host observation hook; weak for standalone QEMU. */\n'
        'extern void qemu_ios_guest_console_cpu(CPUState *cs, '
        'const uint8_t *bytes, size_t len) __attribute__((weak_import));\n')
    console_call = (
        "    ret = qemu_semihosting_console_write(ptr, len);\n"
        "    unlock_user(ptr, buf, 0);\n")
    console_call_replacement = (
        "    if (qemu_ios_guest_console_cpu) {\n"
        "        qemu_ios_guest_console_cpu(cs, (const uint8_t *)ptr, len);\n"
        "    }\n"
        "    ret = qemu_semihosting_console_write(ptr, len);\n"
        "    unlock_user(ptr, buf, 0);\n")
    if (syscalls_text.count(syscalls_include) != 1 or
            syscalls_text.count(console_call) != 1):
        raise RuntimeError(
            "Expected one semihost console hook point; include=%d call=%d" %
            (syscalls_text.count(syscalls_include),
             syscalls_text.count(console_call)))
    syscalls.write_text(
        syscalls_text.replace(syscalls_include, syscalls_include_replacement, 1)
                      .replace(console_call, console_call_replacement, 1),
        encoding="utf-8")

    # 3. Report the guest exit to the bridge and preserve its code in QEMU's
    #    shutdown status instead of terminating the iOS host with exit().
    semihost = source / "semihosting/arm-compat-semi.c"
    text = semihost.read_text(encoding="utf-8")
    include_candidates = [
        '#else\n#include "qemu/cutils.h"\n',
        '#include "semihosting/syscalls.h"\n',
    ]
    matches = [anchor for anchor in include_candidates if text.count(anchor) == 1]
    if len(matches) != 1:
        raise RuntimeError(
            "Expected one recognized semihost exit include anchor; counts=" +
            repr([text.count(anchor) for anchor in include_candidates]))
    include = matches[0]
    hook_declaration = (
        '#include "system/runstate.h"\n'
        '/* Weak iOS-host hooks keep standalone QEMU builds unchanged. */\n'
        'extern void qemu_ios_guest_exit_cpu(CPUState *cs, int status) '
        '__attribute__((weak_import));\n')
    include_replacement = (
        '#else\n#include "qemu/cutils.h"\n' + hook_declaration
        if include == '#else\n#include "qemu/cutils.h"\n'
        else include + hook_declaration
    )
    exit_body = "        gdb_exit(ret);\n        exit(ret);\n"
    exit_replacement = (
        "        gdb_exit(ret);\n"
        "        if (qemu_ios_guest_exit_cpu) {\n"
        "            qemu_ios_guest_exit_cpu(cs, (int)ret);\n"
        "        }\n"
        "        if (semihosting_get_target() == SEMIHOSTING_TARGET_NATIVE) {\n"
        "            qemu_system_shutdown_request_with_code(\n"
        "                SHUTDOWN_CAUSE_GUEST_SHUTDOWN, (int)ret);\n"
        "            return;\n"
        "        }\n"
        "        exit(ret);\n")
    if text.count(include) != 1 or text.count(exit_body) != 1:
        raise RuntimeError(
            "Expected one semihost exit hook point; include=%d exit=%d" %
            (text.count(include), text.count(exit_body)))
    semihost.write_text(
        text.replace(include, include_replacement, 1)
            .replace(exit_body, exit_replacement, 1),
        encoding="utf-8")

    # 4. PL011 carries UEFI/DarwinBoot diagnostics that do not use Arm
    #    semihosting. Route every transmitted byte to the same bound host
    #    console without changing standalone QEMU's UART behavior.
    pl011 = source / "hw/char/pl011.c"
    pl011_text = pl011.read_text(encoding="utf-8")
    pl011_include = '#include "trace.h"\n'
    pl011_include_replacement = (
        '#include "trace.h"\n'
        '\n/* iOS27 embedded-host observation hook; weak for standalone QEMU. */\n'
        'extern void qemu_ios_guest_serial(uint8_t byte) '
        '__attribute__((weak_import));\n')
    pl011_write = "    qemu_chr_fe_write_all(&s->chr, &data, 1);\n"
    pl011_write_replacement = (
        "    if (qemu_ios_guest_serial) {\n"
        "        qemu_ios_guest_serial(data);\n"
        "    }\n"
        "    qemu_chr_fe_write_all(&s->chr, &data, 1);\n")
    if pl011_text.count(pl011_include) != 1 or \
            pl011_text.count(pl011_write) != 1:
        raise RuntimeError(
            "Expected one PL011 serial hook point; include=%d write=%d" %
            (pl011_text.count(pl011_include), pl011_text.count(pl011_write)))
    pl011.write_text(
        pl011_text.replace(
            pl011_include, pl011_include_replacement, 1).replace(
                pl011_write, pl011_write_replacement, 1),
        encoding="utf-8")
    report = {
        "schema": 1,
        "sources": {
            "cpu_exec": {
                "path": str(cpu_exec), "sha256": sha(cpu_exec),
            },
            "semihost_syscalls": {
                "path": str(syscalls), "sha256": sha(syscalls),
            },
            "semihost_exit": {
                "path": str(semihost), "sha256": sha(semihost),
            },
            "pl011_serial": {
                "path": str(pl011), "sha256": sha(pl011),
            },
        },
        "behavior": (
            "the first TCG block, all semihost console writes and native "
            "SYS_EXIT notify the bound iOS host bridge; SYS_EXIT requests "
            "QEMU shutdown with the guest code instead of terminating its host"
        ),
        "start_hook": "qemu_ios_guest_started_cpu",
        "console_hook": "qemu_ios_guest_console_cpu",
        "serial_hook": "qemu_ios_guest_serial",
        "exit_hook": "qemu_ios_guest_exit_cpu",
    }
    (evidence / "embedded-semihost-exit-patch.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report

def build(work: Path, evidence: Path, target_kind: str = "device") -> dict:
    if platform.system() != "Darwin":
        raise RuntimeError("iOS27 cross-build requires an Xcode27 Apple host")
    if target_kind not in ("device", "simulator"):
        raise ValueError("target_kind must be device or simulator")
    target = DEVICE_TARGET if target_kind == "device" else SIMULATOR_TARGET
    work, evidence = work.resolve(), evidence.resolve()
    work.mkdir(parents=True, exist_ok=True)
    evidence.mkdir(parents=True, exist_ok=True)
    if target_kind == "device":
        se, toolchain, build_dependencies = _device_helpers()
    else:
        se, toolchain, build_dependencies = _simulator_helpers()
    env = se._clean_environment(None)
    commands = se._Commands(evidence, env)
    tc = toolchain(commands)
    specs = se._specifications()
    source = work / "sources/qemu"
    qemu = se._git_checkout(commands, source, MODERN_QEMU_REPOSITORY, MODERN_QEMU_COMMIT, work)
    gles_headers = patch_ios_gles_headers(source, evidence)
    semihost_exit = patch_embedded_semihost_exit(source, evidence)
    subprojects = se._prepare_qemu_subprojects(commands, source, work)
    downloads = work / "downloads"
    downloads.mkdir(exist_ok=True)
    wheels = se._prepare_host_wheels(source, downloads, evidence)
    host_python = se._preflight_host_python(commands, source, work)
    flags = ["-target", target, "-isysroot", tc["sdk_path"], "-O3", "-fPIC",
             "-DGLES_SILENCE_DEPRECATION=1", "-Wno-deprecated-declarations"]
    prefix = work / ("prefix-ios27-" + target_kind)
    prefix.mkdir(parents=True, exist_ok=True)
    commands.env.update(CC=tc["clang"], CXX=tc["clang++"], OBJC=tc["clang"],
                        AR=tc["ar"], RANLIB=tc["ranlib"], NM=tc["nm"],
                        STRIP=tc["strip"], CFLAGS=shlex.join(flags),
                        CXXFLAGS=shlex.join(flags), OBJCFLAGS=shlex.join(flags),
                        CPPFLAGS="-I" + str(prefix / "include"),
                        LDFLAGS=shlex.join(flags[:4] + ["-L" + str(prefix / "lib")]),
                        PKG_CONFIG=tc["pkg-config"], PKG_CONFIG_PATH="",
                        PKG_CONFIG_LIBDIR=os.pathsep.join((str(prefix / "lib/pkgconfig"),
                                                           str(prefix / "share/pkgconfig"))))
    recipe = hashlib.sha256((target + MODERN_QEMU_COMMIT + json.dumps(specs, sort_keys=True)).encode()).hexdigest()
    dependencies = build_dependencies(commands, work, prefix, downloads, specs, tc, flags, recipe)
    patch_script = ROOT / "scripts/firmware/patch_qemu_stikjit_universal.py"
    patch_report = evidence / "stikjit-universal-patch.json"
    run([sys.executable, patch_script, source / "tcg/region.c",
         "--host-kind", target_kind, "--output", patch_report], work)
    # The machine is shared ARM code but must be selected for both the 32-bit
    # and AArch64 target config namespaces. Without the aarch64 selector,
    # configure can silently omit VRESEARCH101 from the actual guest target.
    arm_minimal = source / "configs/devices/arm-softmmu/onfw-vresearch101.mak"
    aarch64_minimal = source / "configs/devices/aarch64-softmmu/onfw-vresearch101.mak"
    arm_minimal.write_text(VRESEARCH_DEVICE_CONFIG, encoding="utf-8")
    aarch64_minimal.write_text(VRESEARCH_DEVICE_CONFIG, encoding="utf-8")
    build_dir = work / "qemu-build"
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir()
    native_cc = shlex.join([tc["native_clang"], "-isysroot", tc["native_sdk_path"]])
    configure = [source / "configure", "--target-list=aarch64-softmmu", "--cpu=aarch64",
                 "--cross-prefix=", "--host-cc=" + native_cc, "--python=" + sys.executable,
                 "--cc=" + tc["clang"], "--cxx=" + tc["clang++"], "--objcc=" + tc["clang"],
                 "--extra-cflags=" + shlex.join(flags + ["-I" + str(prefix / "include")]),
                 "--extra-cxxflags=" + shlex.join(flags), "--extra-objcflags=" + shlex.join(flags),
                 "--extra-ldflags=" + shlex.join(flags[:4] + ["-L" + str(prefix / "lib"), "-lcrypto"]),
                 "--enable-tcg", "--enable-pixman", "--without-default-devices",
                 "--with-devices-arm=onfw-vresearch101",
                 "--with-devices-aarch64=onfw-vresearch101",
                 "--without-default-features", "--disable-docs",
                 "--disable-tools", "--disable-guest-agent", "--disable-plugins", "--disable-hvf",
                 "--disable-cocoa", "--disable-slirp", "--disable-rust", "--disable-modules",
                 "--enable-fdt=internal", "--audio-drv-list=", "--disable-werror",
                 "--disable-download"]
    run(configure, build_dir, commands.env)
    # The pinned QEMU exposes optimization as a Meson option; its host-side
    # native TCG JIT is selected by the aarch64-softmmu target and does not expose a
    # tcg_threaded_interpreter option in this revision.
    run([tc["meson"], "configure", build_dir, "-Doptimization=3",
         "-Ddmg=enabled", "-Dlzfse=enabled"], work, commands.env)
    run([tc["ninja"], "-C", build_dir, "reconfigure"], work, commands.env)
    accel_config = verify_native_tcg_config(build_dir)
    devices = (build_dir / "aarch64-softmmu-config-devices.h").read_text(encoding="utf-8")
    if "#define CONFIG_VRESEARCH101 1" not in devices:
        raise RuntimeError("The actual aarch64-softmmu device closure omits CONFIG_VRESEARCH101")
    if "#define CONFIG_ARM_VIRT 1" not in devices:
        raise RuntimeError("The actual aarch64-softmmu device closure omits the selected ARM virt reference board")
    # `--without-default-features` sets optional block formats to disabled.
    # Require both explicit feature selection and real compile commands in
    # the exact target closure, otherwise the app's driver=dmg inputs would
    # fail later at guest launch with a misleading disk error.
    meson_options = json.loads(run(
        [tc["meson"], "introspect", "--buildoptions", build_dir], work,
        commands.env))
    option_values = {item.get("name"): item.get("value")
                     for item in meson_options if isinstance(item, dict)}
    if option_values.get("dmg") != "enabled" or option_values.get("lzfse") != "enabled":
        raise RuntimeError("QEMU DMG/LZFSE options are not both enabled: " +
                           json.dumps({name: option_values.get(name)
                                       for name in ("dmg", "lzfse")}))
    qemu_commands = run(
        [tc["ninja"], "-C", build_dir, "-t", "commands", "qemu-system-aarch64"],
        work, commands.env)
    required_dmg_sources = ("block/dmg.c", "block/dmg-lzfse.c")
    missing_dmg_sources = [name for name in required_dmg_sources if name not in qemu_commands]
    if missing_dmg_sources:
        raise RuntimeError("QEMU AArch64 system link closure omits DMG/LZFSE source(s): " +
                           ", ".join(missing_dmg_sources))
    lzfse_archive = prefix / "lib/liblzfse.a"
    lzfse_header = prefix / "include/lzfse.h"
    if not lzfse_archive.is_file() or not lzfse_header.is_file():
        raise RuntimeError("Pinned LZFSE target archive/header is missing from the iOS prefix")
    run([tc["ninja"], "-C", build_dir, "libqemu-aarch64-softmmu.a"], work, commands.env)
    archive = build_dir / "libqemu-aarch64-softmmu.a"
    if not archive.is_file():
        raise RuntimeError("iOS AArch64 archive was not produced")
    # The standalone executable is never shipped. Its link edge is queried by
    # aarch64_ios_embed.py, which relinks the same object closure with
    # aarch64_qemu_entry.c and aarch64_host_bridge.c replacing system/main.c.
    # Linking the uninstrumented executable here would fail because the three
    # embedded hooks have no implementation in that temporary target.
    link_commands = run(
        [tc["ninja"], "-C", build_dir, "-t", "commands",
         "qemu-system-aarch64"],
        work,
        commands.env,
    )
    if "system_main.c.o" not in link_commands:
        raise RuntimeError("AArch64 link closure has no system/main object")
    report = {
        "schema": 1, "status": "iOS AArch64 archive built; dylib relink not yet run",
        "target": target, "target_kind": target_kind, "qemu_repository": MODERN_QEMU_REPOSITORY,
        "qemu_commit": MODERN_QEMU_COMMIT, "guest_machine": "vresearch101",
        "archive": {"path": str(archive), "sha256": sha(archive), "size": archive.stat().st_size},
        "acceleration_config": accel_config,
        "dmg_backend": {
            "meson_options": {"dmg": option_values["dmg"], "lzfse": option_values["lzfse"]},
            "compiled_sources": list(required_dmg_sources),
            "lzfse_archive": {"path": str(lzfse_archive), "sha256": sha(lzfse_archive),
                              "size": lzfse_archive.stat().st_size},
            "lzfse_header": str(lzfse_header),
            "native_udif_smoke": "scripts/firmware/aarch64_dmg_smoke.py in the xcode-27 Simulator workflow",
        },
        "configure_command": list(map(str, configure)),
        "toolchain": tc, "dependencies": dependencies, "qemu": qemu,
        "qemu_subprojects": subprojects, "host_python": host_python,
        "ios_gles_headers": gles_headers,
        "guest_gpu_bridge_ready": False,
        "aarch64_device_config": {"arm": str(arm_minimal), "aarch64": str(aarch64_minimal),
                                  "closure_contains_vresearch101": True},
        "embedded_semihost_exit": semihost_exit,
        "stikjit_patch": json.loads(patch_report.read_text(encoding="utf-8")),
        "guest_execution": False, "ios_boot": False,
        "next_boundary": "run aarch64_ios_embed.py against this iPhoneOS27 build, then place the dylib in a host app",
    }
    (evidence / "aarch64-ios-device-build.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=Path("build/aarch64-ios-device"))
    parser.add_argument("--evidence", type=Path, default=Path("build/aarch64-ios-device/evidence"))
    parser.add_argument("--target-kind", choices=("device", "simulator"), default="device")
    args = parser.parse_args()
    print(json.dumps(build(args.work, args.evidence, args.target_kind), indent=2))
