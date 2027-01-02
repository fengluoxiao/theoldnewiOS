import argparse
import os
from pathlib import Path
import secrets
import socket
import time


READY = b"ONFBAT1 READY\n"
LINE_CAPACITY = 64
CHARGE_STATES = {"unknown": 0, "unplugged": 1, "charging": 2, "full": 3}


def set_remaining_timeout(connection: socket.socket, deadline: float) -> None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("battery fixture deadline expired")
    connection.settimeout(remaining)


def receive_line(connection: socket.socket, deadline: float, expected: bytes) -> None:
    received = bytearray()
    for _ in range(LINE_CAPACITY):
        set_remaining_timeout(connection, deadline)
        try:
            byte = connection.recv(1)
        except TimeoutError as error:
            raise TimeoutError(f"timed out waiting for {expected.decode('ascii').strip()}") from error
        if not byte:
            raise ConnectionError("battery fixture disconnected before replying")
        received.extend(byte)
        if byte == b"\n":
            if received != expected:
                raise ValueError(f"unexpected battery fixture reply; expected {expected!r}")
            return
    raise ValueError(f"battery fixture reply exceeds {LINE_CAPACITY} bytes")


def exchange(connection: socket.socket, percent: int, state: int,
             sequence: int, deadline: float) -> None:
    if not -1 <= percent <= 100 or not 0 <= state <= 3 or not 1 <= sequence <= 0xFFFFFFFF:
        raise ValueError("invalid battery percentage, charging state, or sequence")
    receive_line(connection, deadline, READY)
    set_remaining_timeout(connection, deadline)
    connection.sendall(f"ONFBAT1 SET {sequence} {percent} {state}\n".encode("ascii"))
    receive_line(connection, deadline, f"ONFBAT1 ACK {sequence}\n".encode("ascii"))


def send_sample(socket_path: Path, percent: int, state: int, timeout: float = 5.0) -> int:
    if not 0 < timeout <= 120:
        raise ValueError("timeout must be greater than zero and at most 120 seconds")
    if not hasattr(socket, "AF_UNIX"):
        raise OSError("this Python build does not expose AF_UNIX; use a compatible host")
    deadline = time.monotonic() + timeout
    sequence = 1 + secrets.randbelow(0xFFFFFFFF)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        set_remaining_timeout(connection, deadline)
        connection.connect(os.fspath(socket_path))
        exchange(connection, percent, state, sequence, deadline)
    return sequence


def main() -> None:
    parser = argparse.ArgumentParser(description="Send one manual reading to the isolated Linux battery fixture.")
    parser.add_argument("socket", type=Path, help="local AF_UNIX dev socket from the Linux-only fixture")
    parser.add_argument("percent", type=int, help="battery level 0–100, or -1 if unknown")
    parser.add_argument("state", choices=CHARGE_STATES)
    parser.add_argument("--timeout", type=float, default=5.0, help="overall deadline in seconds (default 5)")
    args = parser.parse_args()
    try:
        sequence = send_sample(args.socket, args.percent, CHARGE_STATES[args.state], args.timeout)
    except (OSError, ValueError) as error:
        parser.exit(1, f"battery sender: {error}\n")
    print(f"Linux fixture acknowledged sample {sequence} before disconnect.")


if __name__ == "__main__":
    main()
