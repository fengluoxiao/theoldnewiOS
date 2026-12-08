"""Check that literal pools and Thumb padding do not become fake missing ops."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import inventory_instructions as inventory


def fixture():
    code = bytes.fromhex("002001e0ff0001307047")
    segment = struct.pack("<II16sIIIIIIII", 1, 124, b"__TEXT", 0x1000, 0x1000,
                          0, 0x400, 7, 5, 1, 0)
    section = struct.pack("<16s16sIIIIIIIII", b"__text", b"__TEXT", 0x1200, len(code),
                          0x200, 1, 0, 0, 0x80000400, 0, 0)
    commands = segment + section + struct.pack("<IIII", 0x26, 16, 0x300, 3)
    commands += struct.pack("<IIII", 0x29, 16, 0x310, 8)
    image = bytearray(0x400)
    image[:28] = struct.pack("<IIIIIII", 0xfeedface, 12, 9, 2, 3, len(commands), 0)
    image[28:28 + len(commands)] = commands
    image[0x200:0x200 + len(code)] = code
    image[0x300:0x303] = b"\x81\x04\0"  # 0x201: Thumb function at __TEXT + 0x200.
    image[0x310:0x318] = struct.pack("<IHH", 0x204, 1, 2)
    return bytes(image)


class InventoryTests(unittest.TestCase):
    def test_thumb_byte_table_and_alignment_padding_are_excluded(self):
        unique = {}
        result = inventory.inventory_image("test", fixture(), unique)
        self.assertEqual(result["decoded_instructions"], 4)
        self.assertEqual(result["decoded_bytes"], 8)
        self.assertEqual(result["excluded_data_bytes"], 1)
        self.assertEqual(result["padding_bytes"], 1)
        self.assertEqual(result["undecoded_bytes"], 0)
        self.assertEqual({mode for mode, _ in unique}, {"thumb"})
        self.assertTrue(all(int(example["address"], 16) % 2 == 0
                            for item in unique.values() for example in item["examples"]))

    def test_function_start_uleb_is_bounded_and_zero_terminates(self):
        self.assertEqual(list(inventory.uleb_values(b"\x81\x04\x20\0\x40")), [0x201, 0x20])
        with self.assertRaises(ValueError):
            list(inventory.uleb_values(b"\x81"))
        with self.assertRaises(ValueError):
            list(inventory.uleb_values(b"\x81" * 10))

    def test_encrypted_code_is_not_reported_as_instruction_coverage(self):
        image = bytearray(fixture())
        struct.pack_into("<I", image, 16, 4)
        size = struct.unpack_from("<I", image, 20)[0]
        struct.pack_into("<I", image, 20, size + 20)
        struct.pack_into("<IIIII", image, 28 + size, 0x21, 20, 0x200, 10, 1)
        with self.assertRaisesRegex(ValueError, "Encrypted"):
            inventory.layout(image)

    def test_truncated_ipa_is_an_explicit_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.ipa"
            path.write_bytes(b"PK\x03\x04")
            with self.assertRaisesRegex(ValueError, "unreadable ZIP"):
                list(inventory.images(path))


if __name__ == "__main__":
    unittest.main()
