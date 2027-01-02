# iDroidmony Linux battery fixture

This opt-in fixture contains only an authored ARM64 Linux `/init` that receives battery telemetry. It does not replace the product's initramfs or EROFS image, read Apple firmware, use a data disk, modify JIT, or run ikernel. Use it with a separately configured, authorized Linux-only harness.

```text
python -B scripts/firmware/idroidmony_battery_fixture.py battery-probe-initrd.gz --zig <zig-executable>
```

The standalone gzip-newc initramfs contains only `/init` and empty `/dev`, `/sys`, and `/run` directories. The kernel must support gzip initramfs, devtmpfs, sysfs, tmpfs, and `CONFIG_VIRTIO_CONSOLE`. The fixture verifies the `moe.n4tsu.droidmony.dev` name for `/dev/vport0p3`; it does not open the panel (`ctl`) or provisioning (`snd`) ports.

| Direction | Wire line (newline-terminated) |
| --- | --- |
| Linux → host | `ONFBAT1 READY` |
| Host → Linux | `ONFBAT1 SET <sequence> <percent> <state>` |
| Linux → host | `ONFBAT1 ACK <sequence>` |

The sequence is a nonzero uint32. Percent is `0`–`100` or `-1` for unknown; state is `0` unknown, `1` unplugged, `2` charging, or `3` full. The sender waits for the exact `READY` before transmitting and requires the matching `ACK` within one overall timeout. An old guest sends no `READY` and receives no battery record. A persistent host implementation should refresh an active session at intervals of 15 seconds or less.

On a host with Python `AF_UNIX` support, point the one-shot sender at the Linux-only harness's local `dev` socket. This sends a manually supplied value and disconnects; it does not continuously mirror the host's battery.

```text
python -B scripts/firmware/idroidmony_battery_sender.py /path/to/dev 61 charging --timeout 5
```

An `ACK` confirms atomic publication of `/run/oldnew-host-battery.json` only. The JSON contains the sequence, nullable percent, charge state, and a guest-monotonic observation time and lease. The fixture removes the snapshot after a detected disconnect or 45 seconds without a valid update. The pinned console does not distinguish a host reconnect faster than its polling interval, so do not use this fixture for strict session isolation. It does not expose `/sys/class/power_supply`, verify nested iOS battery reporting, or claim that a status bar shows the host data.

`python -B -m unittest tests.test_host_battery_wire` checks the protocol and initramfs structure. The sender tests use a synthetic peer on local sockets only; systems without Python `AF_UNIX` still exercise the handshake using a socket pair. With Zig on `PATH` or in `ZIG`, the tests also cross-compile the static AArch64 init. They do not execute the Linux guest or verify a physical device.
