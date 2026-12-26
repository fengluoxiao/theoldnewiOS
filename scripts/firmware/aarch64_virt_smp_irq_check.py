#!/usr/bin/env python3
"""Run the authored AArch64 SMP IRQ ELF with the standalone Xcode 27 TCI engine."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import platform
import subprocess

if __package__:
    from .aarch64_engine_build import QEMU_COMMIT, QEMU_URL, tci_config_evidence
    from .aarch64_guest_elf_contract import ROOT, build as build_guest, sha
else:
    from aarch64_engine_build import QEMU_COMMIT, QEMU_URL, tci_config_evidence
    from aarch64_guest_elf_contract import ROOT, build as build_guest, sha


FIXTURE = ROOT / "tests/firmware-arm64-virt-smp-irq-fixture.S"
PASS = b"SMP-IRQ PASS: SGI1 0->1; VTIMER27 CPU0=1 CPU1=1; WFI returned\n"
CONTROL = b"SMP-IRQ CONTROL: PSCI CPU1 unavailable\n"
TIMEOUT = 40


def verified_engine(path: Path, binary_override: Path | None) -> Path:
    report = json.loads(path.read_text(encoding="utf-8"))
    backend = tci_config_evidence(path.with_name("config-host.h"))
    if (report["qemu_repository"] != QEMU_URL or report["qemu_commit"] != QEMU_COMMIT or
            report.get("tcg_backend") != backend):
        raise RuntimeError("Not a matching pinned standalone TCI build receipt")
    record = report["binary"]
    binary = (binary_override or Path(record["path"])).resolve(strict=True)
    if (not binary.is_file() or binary.name != "qemu-system-aarch64" or
            binary.stat().st_size != record["size"] or sha(binary) != record["sha256"]):
        raise RuntimeError("Standalone engine binary does not match the TCI build receipt")
    return binary


def verdict(vcpus: int, exit_status: int | None, console: bytes) -> bool:
    if vcpus == 2:
        return type(exit_status) is int and exit_status == 0 and console == PASS
    if vcpus == 1:
        return type(exit_status) is int and exit_status == 1 and console == CONTROL
    raise ValueError("Only the two-vCPU test and one-vCPU control are supported")


def run_case(qemu: Path, elf: Path, work: Path, vcpus: int) -> dict:
    console_path = work / f"vcpu{vcpus}-console.log"
    process_path = work / f"vcpu{vcpus}-qemu.log"
    args = [str(qemu), "-no-user-config", "-nodefaults",
            "-machine", "virt,virtualization=off,gic-version=2", "-cpu", "max",
            "-accel", "tcg,thread=single", "-smp", str(vcpus), "-m", "128M",
            "-display", "none", "-monitor", "none", "-serial", "none", "-nic", "none",
            "-chardev", f"file,id=guest-console,path={console_path.name}",
            "-semihosting-config", "enable=on,target=native,chardev=guest-console",
            "-no-reboot", "-kernel", str(elf)]
    status = None
    with process_path.open("wb") as log:
        try:
            status = subprocess.run(args, cwd=work, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, timeout=TIMEOUT).returncode
        except subprocess.TimeoutExpired:
            pass  # subprocess.run killed and reaped this child; preserve its logs.
    console = console_path.read_bytes() if console_path.is_file() else b""
    return {"vcpus": vcpus, "status": status, "timed_out": status is None,
            "passed": verdict(vcpus, status, console), "argv": args,
            "console": console.decode("ascii", errors="backslashreplace"),
            "console_log": console_path.name, "process_log": process_path.name}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--compile-only", action="store_true", help="Build/inspect the ELF on Windows or macOS")
    mode.add_argument("--engine-report", type=Path, help="Existing Xcode 27 standalone TCI build receipt")
    parser.add_argument("--qemu-binary", type=Path, help="Relocated binary matching the engine receipt")
    parser.add_argument("--compiler", help="Clang executable for ELF assembly")
    parser.add_argument("--work", type=Path, required=True, help="New output directory")
    args = parser.parse_args()
    if args.qemu_binary and args.compile_only:
        parser.error("--qemu-binary requires --engine-report")
    if not args.compile_only and (platform.system() != "Darwin" or
                                  platform.machine().lower() not in ("arm64", "aarch64")):
        parser.error("Guest execution requires the Xcode 27 arm64 macOS runner")

    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=False)
    report = {"schema": 1, "result": "failed", "scope": "authored generic QEMU virt; no Apple inputs",
              "guest_execution_verified": False, "ios_simulator_execution": False,
              "physical_device": False, "apple_firmware_executed": False}
    try:
        compiler = args.compiler
        if not args.compile_only:
            report["xcode"] = subprocess.check_output(
                ["bash", ROOT / "scripts/xcode-version.sh"], text=True, timeout=30).strip()
            compiler = compiler or subprocess.check_output(
                ["xcrun", "--sdk", "macosx", "-f", "clang"], text=True, timeout=30).strip()
        guest_dir = work / "guest"
        report["guest"] = build_guest(guest_dir, compiler, fixture=FIXTURE,
                                      linker_script=FIXTURE.with_suffix(".ld"))
        if args.compile_only:
            report["result"] = "compiled-only"
        else:
            qemu = verified_engine(args.engine_report, args.qemu_binary)
            report["engine_report_sha256"] = sha(args.engine_report)
            report["qemu_pin"] = QEMU_COMMIT
            report["qemu_sha256"] = sha(qemu)
            report["backend"] = "tci"
            elf = guest_dir / f"{FIXTURE.stem}.elf"
            report["cases"] = [run_case(qemu, elf, work, vcpus) for vcpus in (2, 1)]
            if not all(case["passed"] for case in report["cases"]):
                raise RuntimeError("SMP IRQ or missing-CPU1 control failed; inspect case logs")
            report.update(result="pass", guest_execution_verified=True)
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        (work / "aarch64-virt-smp-irq-check.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
