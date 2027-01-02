from concurrent.futures import ThreadPoolExecutor
import gzip
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import unittest

from scripts.firmware import idroidmony_battery_fixture as builder
from scripts.firmware import idroidmony_battery_sender as sender


ROOT = Path(__file__).resolve().parents[1]
INCLUDE = ROOT / "firmware/ios"
FIXTURE = ROOT / "tests/firmware-host-battery-wire.c"
PROBE = ROOT / "scripts/firmware/idroidmony_linux_battery_probe.c"


class HostBatterySenderTests(unittest.TestCase):
    def test_fragmented_ready_and_ack(self) -> None:
        connection, peer = socket.socketpair()
        with connection, peer:
            def reply() -> None:
                peer.settimeout(3)
                peer.sendall(b"ONFBAT1 RE")
                peer.sendall(b"ADY\n")
                with peer.makefile("rb") as stream:
                    self.assertEqual(stream.readline(64), b"ONFBAT1 SET 42 61 2\n")
                peer.sendall(b"ONFBAT1 ACK ")
                peer.sendall(b"42\n")

            with ThreadPoolExecutor(max_workers=1) as worker:
                response = worker.submit(reply)
                sender.exchange(connection, 61, 2, 42, time.monotonic() + 3)
                response.result(timeout=3)

    def test_nonexact_or_overlong_ready_sends_nothing(self) -> None:
        for ready in (b"ONFBAT1 READY\r\n", b"x" * 64 + b"\n"):
            connection, peer = socket.socketpair()
            with self.subTest(ready=ready), connection, peer:
                peer.sendall(ready)
                with self.assertRaises(ValueError):
                    sender.exchange(connection, 61, 2, 42, time.monotonic() + 3)
                peer.setblocking(False)
                with self.assertRaises(BlockingIOError):
                    peer.recv(1)

    def test_unmatched_ack_fails(self) -> None:
        connection, peer = socket.socketpair()
        with connection, peer:
            def reply() -> None:
                peer.settimeout(3)
                peer.sendall(sender.READY)
                with peer.makefile("rb") as stream:
                    self.assertEqual(stream.readline(64), b"ONFBAT1 SET 42 -1 0\n")
                peer.sendall(b"ONFBAT1 ACK 41\n")

            with ThreadPoolExecutor(max_workers=1) as worker:
                response = worker.submit(reply)
                with self.assertRaisesRegex(ValueError, "ACK 42"):
                    sender.exchange(connection, -1, 0, 42, time.monotonic() + 3)
                response.result(timeout=3)

    def test_absent_ready_and_ack_time_out(self) -> None:
        for initial_reply, step in ((b"", "READY"), (sender.READY, "ACK")):
            connection, peer = socket.socketpair()
            with self.subTest(step=step), connection, peer:
                if initial_reply:
                    peer.sendall(initial_reply)
                with self.assertRaisesRegex(TimeoutError, step):
                    sender.exchange(connection, -1, 0, 42, time.monotonic() + 0.25)
                if not initial_reply:
                    peer.setblocking(False)
                    with self.assertRaises(BlockingIOError):
                        peer.recv(1)

    @unittest.skipUnless(hasattr(socket, "AF_UNIX"), "Python has no AF_UNIX path sockets")
    def test_connects_to_synthetic_local_dev_socket(self) -> None:
        temp_dir = "/tmp" if os.name == "posix" else None
        with tempfile.TemporaryDirectory(dir=temp_dir) as directory, \
                socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            path = Path(directory) / "dev"
            listener.bind(str(path))
            listener.listen()
            listener.settimeout(3)

            def reply() -> int:
                connection, _ = listener.accept()
                with connection:
                    connection.settimeout(3)
                    connection.sendall(sender.READY)
                    with connection.makefile("rb") as stream:
                        fields = stream.readline(64).split()
                    self.assertEqual(fields[:2], [b"ONFBAT1", b"SET"])
                    self.assertEqual(fields[3:], [b"-1", b"0"])
                    connection.sendall(b"ONFBAT1 ACK " + fields[2] + b"\n")
                    return int(fields[2])

            with ThreadPoolExecutor(max_workers=1) as worker:
                response = worker.submit(reply)
                self.assertEqual(sender.send_sample(path, -1, 0, 3), response.result(timeout=3))


class HostBatteryWireTests(unittest.TestCase):
    def test_native_wire_parser_and_formatter(self) -> None:
        zig = os.environ.get("ZIG") or shutil.which("zig")
        clang = shutil.which("clang")
        if not zig and not clang:
            self.skipTest("native C fixture requires Clang or Zig (PATH or ZIG variable)")
        command = [zig, "cc"] if zig else [clang]
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / ("battery-wire.exe" if os.name == "nt" else "battery-wire")
            subprocess.run([*command, "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-I", str(INCLUDE), str(FIXTURE), "-o", str(executable)],
                           check=True, timeout=180)
            subprocess.run([str(executable)], check=True, timeout=10)

    def test_cross_builds_isolated_linux_initramfs(self) -> None:
        zig = os.environ.get("ZIG") or shutil.which("zig")
        if not zig:
            self.skipTest("AArch64 Linux ELF fixture requires Zig (PATH or ZIG variable)")
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "idroidmony-linux-battery-probe"
            builder.compile_init(zig, executable)
            image = executable.read_bytes()
        archived = builder.build_archive(image)
        self.assertEqual(archived, builder.build_archive(image))
        uncompressed = gzip.decompress(archived)
        position = 0
        entries = {}
        while position < len(uncompressed):
            self.assertEqual(uncompressed[position:position + 6], b"070701")
            header = uncompressed[position + 6:position + 110]
            mode = int(header[8:16], 16)
            size = int(header[48:56], 16)
            name_size = int(header[88:96], 16)
            position += 110
            name = uncompressed[position:position + name_size - 1].decode("ascii")
            self.assertEqual(uncompressed[position + name_size - 1], 0)
            position = (position + name_size + 3) & ~3
            self.assertNotIn(name, entries)
            entries[name] = (mode, uncompressed[position:position + size])
            position = (position + size + 3) & ~3
        self.assertEqual(set(entries), {"dev", "run", "sys", "init", "TRAILER!!!"})
        self.assertEqual(entries["init"], (0o100755, image))
        self.assertEqual(entries["TRAILER!!!"], (0, b""))
        self.assertEqual(struct.unpack_from("<HH", image, 16), (2, 183))

    def test_initramfs_rejects_wrong_architecture_or_interpreter(self) -> None:
        image = bytearray(120)
        image[:6] = b"\x7fELF\x02\x01"
        struct.pack_into("<HH", image, 16, 2, 183)
        struct.pack_into("<Q", image, 32, 64)
        struct.pack_into("<HH", image, 54, 56, 1)
        struct.pack_into("<I", image, 64, 1)
        self.assertTrue(builder.build_archive(image))
        for offset, format_string, value in ((18, "<H", 62), (64, "<I", 3), (54, "<H", 1)):
            invalid = image.copy()
            struct.pack_into(format_string, invalid, offset, value)
            with self.assertRaises(ValueError):
                builder.build_archive(invalid)

    def test_probe_acks_only_after_atomic_linux_snapshot(self) -> None:
        source = PROBE.read_text(encoding="utf-8")
        publication = source.split("static bool publish_sample(", 1)[1].split(
            "static void receive_snapshots(", 1)[0]
        self.assertLess(publication.index("mkstemp(file)"), publication.index("dprintf(descriptor,"))
        self.assertLess(publication.index("close(descriptor)"), publication.index("rename(file, Snapshot)"))
        receiver = source.split("static void receive_snapshots(", 1)[1].split("int main(void)", 1)[0]
        self.assertLess(receiver.index("discard_pending_input(descriptor)"),
                        receiver.index("ONFBatteryWireReadyLine"))
        self.assertLess(receiver.index("event.revents & (POLLERR | POLLHUP | POLLNVAL)"),
                        receiver.index("read(descriptor,"))
        self.assertLess(receiver.index("if (!publish_sample(sample, now)) return;"),
                        receiver.index("ONFBatteryWireEncodeAck(ack, sample.sequence)"))
        self.assertIn("if (valid_until && now >= valid_until)", receiver)
        self.assertIn('"/run/oldnew-host-battery.json"', source)
        self.assertNotIn("/sys/class/power_supply", source)
        for unrelated in ("fwprep", "ikernel", "KernariumLinux", "disk0s1", "IPSW"):
            self.assertNotIn(unrelated, PROBE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
