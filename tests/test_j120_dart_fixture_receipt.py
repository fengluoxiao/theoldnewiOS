from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "firmware"))
import j120_dart_fixture_receipt as dart

RECEIPT = Path(r"D:/OldNewiOS/outputs/firmware-research/j120-native-work-20261225-v4/qemu-smoke-dart-mapper-v1/native-fixture-receipt.json")


class J120DartFixtureReceiptTests(unittest.TestCase):
    def test_archived_dart_fixture_is_bound_when_present(self):
        if not RECEIPT.is_file():
            self.skipTest("native DART fixture artifacts are not present")
        result = dart.validate(RECEIPT)
        self.assertEqual(result["binding"], "bound")
        self.assertTrue(result["checks"]["threePositiveRuns"])
        self.assertTrue(result["checks"]["negativeMissingStop"])
        self.assertEqual(result["derived"]["aicIrqCoverage"], [
            {"node": "dart-apcie0", "irq": 271, "connected": True,
             "note": "only one DT interrupt and one model output"}
        ])
        operations = result["receipt"]["dartProfile"]["operations"]
        self.assertIn("two-level 4 KiB page walk writes and reads through IOMMU memory region",
                      operations)
        self.assertIn("invalid second-level PTE reports PTE_INVLD and IOVA", operations)
        self.assertFalse(result["receipt"]["guestBoundary"]["springBoardVerified"])
        self.assertFalse(result["receipt"]["guestBoundary"]["touchVerified"])

    def test_missing_receipt_is_unverified(self):
        with tempfile.TemporaryDirectory() as directory:
            receipt = Path(directory) / "native-fixture-receipt.json"
            receipt.write_text("{}", encoding="utf-8")
            result = dart.validate(receipt)
            self.assertEqual(result["binding"], "unverified")


if __name__ == "__main__":
    unittest.main()
