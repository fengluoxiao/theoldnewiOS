#!/usr/bin/env python3
"""Build and inspect the authored AArch64 ROM as a loadable ELF64 image.

This never launches a guest or QEMU. It only creates a freestanding AArch64
ELF with an explicit 0x40000000 entry/RAM contract for the future host bridge.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/firmware-arm64-guest.S"
LINKER = ROOT / "tests/firmware-arm64-guest.ld"
EM_AARCH64 = 183
PT_LOAD = 1

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def run(args: list[str], cwd: Path) -> str:
    result = subprocess.run([str(item) for item in args], cwd=cwd,
                            capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError("command failed: " + " ".join(map(str, args)) +
                           "\n" + result.stderr[-4000:])
    return result.stdout


def find_lld(compiler: str) -> str:
    """Return an actual LLVM linker path accepted by Xcode clang.

    Xcode clang rejects the bare ``-fuse-ld=lld`` spelling when its linker
    search path does not expose a binary named ``lld``.  The cross guest has no
    system libraries, so use the concrete ``ld.lld`` shipped by Xcode or the
    LLVM formula installed by the xcode-27 workflow.
    """
    candidates = [Path(compiler).resolve().with_name("ld.lld")]
    for name in ("ld.lld", "lld"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found).resolve())
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise RuntimeError(
        "ld.lld is required for the freestanding AArch64 guest; "
        "install LLVM or expose ld.lld on PATH")

def inspect_elf(path: Path) -> dict:
    data = path.read_bytes()
    if data[:4] != b"\x7fELF" or data[4:7] != bytes((2, 1, 1)):
        raise RuntimeError("guest image is not ELF64 little-endian")
    if struct.unpack_from("<H", data, 18)[0] != EM_AARCH64:
        raise RuntimeError("guest image is not EM_AARCH64")
    entry = struct.unpack_from("<Q", data, 24)[0]
    phoff = struct.unpack_from("<Q", data, 32)[0]
    phentsize, phnum = struct.unpack_from("<HH", data, 54)
    if phentsize < 56 or phoff + phentsize * phnum > len(data):
        raise RuntimeError("invalid program-header table")
    loads = []
    for index in range(phnum):
        ph = data[phoff + index * phentsize:phoff + (index + 1) * phentsize]
        if struct.unpack_from("<I", ph, 0)[0] != PT_LOAD:
            continue
        loads.append({
            "vaddr": struct.unpack_from("<Q", ph, 16)[0],
            "filesz": struct.unpack_from("<Q", ph, 32)[0],
            "memsz": struct.unpack_from("<Q", ph, 40)[0],
            "flags": struct.unpack_from("<I", ph, 4)[0],
        })
    if not loads or not any(item["vaddr"] <= entry < item["vaddr"] + item["memsz"] for item in loads):
        raise RuntimeError("entry is not inside a PT_LOAD segment")
    if entry != 0x40000000:
        raise RuntimeError("guest entry does not match RAM_BASE 0x40000000")
    if not any(item["vaddr"] <= 0x40000000 < item["vaddr"] + item["memsz"] for item in loads):
        raise RuntimeError("RAM_BASE is not covered by a PT_LOAD segment")
    return {"class": "ELF64", "machine": "EM_AARCH64", "entry": entry,
            "load_segments": loads, "sha256": sha(path), "size": path.stat().st_size}

def build(output: Path, compiler: str | None = None) -> dict:
    if platform.system() not in ("Windows", "Darwin"):
        raise RuntimeError("AArch64 ROM contract is restricted to Windows/macOS; no Linux/WSL")
    compiler = compiler or shutil.which("clang")
    if not compiler:
        raise RuntimeError("clang is required on the Xcode27 runner")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    obj = output / "firmware-arm64-guest.o"
    elf = output / "firmware-arm64-guest.elf"
    linker = find_lld(compiler)
    compile_command = [compiler, "--target=aarch64-none-eabi", "-c",
                       "-x", "assembler-with-cpp", str(FIXTURE), "-o", str(obj)]
    run(compile_command, output)
    link_command = [compiler, "--target=aarch64-none-eabi", "-nostdlib",
                    "-fuse-ld=" + linker, "-Wl,-T," + str(LINKER),
                    "-Wl,--build-id=none", str(obj), "-o", str(elf)]
    run(link_command, output)
    report = {
        "schema": 1,
        "scope": "authored AArch64 ELF64 link and PT_LOAD contract; no QEMU/guest execution",
        "fixture": {"path": str(FIXTURE), "sha256": sha(FIXTURE)},
        "linker_script": {"path": str(LINKER), "sha256": sha(LINKER)},
        "compile_command": list(map(str, compile_command)),
        "link_command": list(map(str, link_command)),
        "linker": {"path": linker, "sha256": sha(Path(linker))},
        "object_sha256": sha(obj),
        "elf": inspect_elf(elf),
        "guest_execution": False,
        "next_boundary": "load this ELF through onios_aarch64_host_load_elf and execute it with an embedded AArch64 machine",
    }
    (output / "aarch64-guest-elf-contract.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/aarch64-guest-elf-contract"))
    parser.add_argument("--compiler")
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.compiler), indent=2, sort_keys=True))
