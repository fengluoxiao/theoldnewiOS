#!/usr/bin/env python3
"""Fail-closed contracts for the standalone AArch64 SMP IRQ check."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.firmware import aarch64_engine_build as engine_build
from scripts.firmware import aarch64_virt_smp_irq_check as smp_check


class AArch64VirtSmpIrqContract(unittest.TestCase):
    def test_requires_real_generated_tci_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config-host.h"
            path.write_text("#define CONFIG_TCG 1\n#define CONFIG_TCG_INTERPRETER\n", encoding="utf-8")
            self.assertEqual("tci", engine_build.tci_config_evidence(path)["name"])
            for content in (
                "#define CONFIG_TCG 1\n",
                "#define CONFIG_TCG 1\n#define CONFIG_TCG_INTERPRETER 0\n",
                "#define CONFIG_TCG 1\n#define CONFIG_TCG_INTERPRETER 1\n#define CONFIG_HVF 1\n",
            ):
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(RuntimeError):
                    engine_build.tci_config_evidence(path)

    def test_tci_receipt_verifies_pinned_source_config_and_binary_hash(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            config = directory / "config-host.h"
            config.write_text("#define CONFIG_TCG 1\n#define CONFIG_TCG_INTERPRETER\n", encoding="utf-8")
            executable = directory / "qemu-system-aarch64"
            executable.write_bytes(b"fixture")
            config_pin = engine_build.tci_config_evidence(config)
            receipt = {
                "qemu_repository": engine_build.QEMU_URL,
                "qemu_commit": engine_build.QEMU_COMMIT,
                "tcg_backend": config_pin,
                "binary": {"path": str(executable), "size": 7, "sha256": smp_check.sha(executable)},
            }
            record = directory / "aarch64-engine-build.json"
            record.write_text(json.dumps(receipt), encoding="utf-8")
            self.assertEqual(executable.resolve(), smp_check.verified_engine(record, None))
            executable.write_bytes(b"changed")  # same size, different bytes
            with self.assertRaises(RuntimeError):
                smp_check.verified_engine(record, None)
            executable.write_bytes(b"fixture")
            config.write_text(config.read_text(encoding="utf-8") + "/* changed */\n", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                smp_check.verified_engine(record, None)

    def test_both_case_verdicts_require_exact_exit_and_guest_console(self):
        self.assertTrue(smp_check.verdict(2, 0, smp_check.PASS))
        self.assertFalse(smp_check.verdict(2, 1, smp_check.PASS))
        self.assertFalse(smp_check.verdict(2, 0, smp_check.PASS + b"duplicate\n"))
        self.assertTrue(smp_check.verdict(1, 1, smp_check.CONTROL))
        for status, output in ((1, b"!"), (None, smp_check.CONTROL),
                               (0, smp_check.PASS), (1, smp_check.PASS)):
            with self.subTest(status=status, output=output):
                self.assertFalse(smp_check.verdict(1, status, output))

    def test_each_guest_run_is_no_jit_single_host_thread_and_has_deadline(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            elf = work / "guest.elf"
            elf.write_bytes(b"authored ELF marker")
            commands = []

            def fake_run(args, *, cwd, stdin, stdout, stderr, timeout):
                commands.append((args, cwd, timeout))
                Path(cwd, f"vcpu{args[args.index('-smp') + 1]}-console.log").write_bytes(
                    smp_check.PASS if args[args.index("-smp") + 1] == "2" else smp_check.CONTROL)
                stdout.write(b"simulated process output")
                return subprocess.CompletedProcess(args, 0 if args[args.index("-smp") + 1] == "2" else 1)

            qemu = work / "qemu-system-aarch64"
            qemu.write_bytes(b"fake executable")
            with patch.object(smp_check.subprocess, "run", side_effect=fake_run):
                both = smp_check.run_case(qemu, elf, work, 2)
                single = smp_check.run_case(qemu, elf, work, 1)
            self.assertTrue(both["passed"] and single["passed"])
            for argv, cwd, timeout in commands:
                self.assertEqual(work, cwd)
                self.assertEqual(smp_check.TIMEOUT, timeout)
                self.assertIn("-smp", argv)
                self.assertEqual("tcg,thread=single", argv[argv.index("-accel") + 1])
                self.assertIn("virt,virtualization=off,gic-version=2", argv)
                self.assertIn("-semihosting-config", argv)
                self.assertEqual(str(elf), argv[-1])
                self.assertFalse(set(argv) & {"-drive", "-bios", "-pflash", "-initrd", "-netdev"})

    def test_timeout_preserves_partial_console_and_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)

            def timed_out(args, **kwargs):
                (work / "vcpu2-console.log").write_bytes(smp_check.PASS)
                raise subprocess.TimeoutExpired(args, kwargs["timeout"])

            with patch.object(smp_check.subprocess, "run", side_effect=timed_out):
                result = smp_check.run_case(work / "qemu", work / "guest.elf", work, 2)
            self.assertTrue(result["timed_out"])
            self.assertFalse(result["passed"])
            self.assertEqual((work / result["console_log"]).read_bytes(), smp_check.PASS)

    def test_compile_only_receipt_never_claims_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary) / "build"
            with (patch.object(sys, "argv", ["check", "--compile-only", "--work", str(work)]),
                  patch.object(smp_check, "build_guest", return_value={"guest_execution": False}) as build,
                  patch.object(smp_check, "run_case") as run,
                  patch("builtins.print")):
                smp_check.main()
            build.assert_called_once_with(work.resolve() / "guest", None, fixture=smp_check.FIXTURE,
                                          linker_script=smp_check.FIXTURE.with_suffix(".ld"))
            run.assert_not_called()
            report = json.loads((work / "aarch64-virt-smp-irq-check.json").read_text(encoding="utf-8"))
            self.assertEqual(report["result"], "compiled-only")
            for key in ("guest_execution_verified", "ios_simulator_execution", "physical_device",
                        "apple_firmware_executed"):
                self.assertIs(report[key], False)


if __name__ == "__main__":
    unittest.main()
