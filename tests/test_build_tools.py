"""Exercise toolchain detection with real subprocesses and complete pipe output."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GIT_BASH = Path("C:/Program Files/Git/bin/bash.exe")
BASH = str(GIT_BASH) if os.name == "nt" and GIT_BASH.exists() else shutil.which("bash")


@unittest.skipUnless(BASH, "Bash is required for build-script checks")
class ToolchainDetectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="oldnewios-build-test-")
        self.addCleanup(self.temp.cleanup)
        self.bin = Path(self.temp.name)
        fake = self.bin / "xcodebuild"
        fake.write_text(
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            'if [[ "${MOCK_XCODE_EXIT:-0}" != 0 ]]; then\n'
            '  printf "mock xcodebuild failure\\n" >&2\n'
            '  exit "$MOCK_XCODE_EXIT"\n'
            "fi\n"
            'printf "%s\\n" "${MOCK_XCODE_VERSION:-Xcode 27.1}"\n'
            # More than a pipe buffer: a consumer that exits after one line
            # reliably breaks the producer. Production detection must drain it.
            'for ((i=0; i<8192; i++)); do printf "Build version 27B100 detail %s\\n" "$i"; done\n',
            encoding="utf-8", newline="\n",
        )
        fake.chmod(0o755)
        self.env = dict(os.environ)
        self.env["PATH"] = str(self.bin) + os.pathsep + self.env["PATH"]

    def detect(self, **overrides):
        return subprocess.run(
            [BASH, "scripts/xcode-version.sh"], cwd=ROOT,
            env=dict(self.env, **overrides), capture_output=True, text=True,
            timeout=15,
        )

    def test_drains_version_output_without_breaking_the_producer(self):
        result = self.detect()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "Xcode 27.1")
        self.assertEqual(result.stderr, "")

    def test_rejects_a_different_major_version(self):
        result = self.detect(MOCK_XCODE_VERSION="Xcode 26.6")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Xcode 27 is required", result.stderr)

    def test_preserves_xcodebuild_failure_status(self):
        result = self.detect(MOCK_XCODE_EXIT="65")
        self.assertEqual(result.returncode, 65)
        self.assertIn("mock xcodebuild failure", result.stderr)

    def test_logging_pipeline_preserves_a_build_failure(self):
        result = subprocess.run(
            [BASH, "-eo", "pipefail", "-c", "(exit 65) | tee /dev/null"],
            cwd=ROOT, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 65)


if __name__ == "__main__":
    unittest.main()
