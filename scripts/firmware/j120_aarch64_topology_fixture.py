#!/usr/bin/env python3
"""Offline generic AArch64 three-vCPU reset/topology fixture.

This is an authored state-machine test, not an Apple CPU model.  It consumes
the decoded J120 DeviceTree only to obtain the three CPU identities and their
initial ``running``/``waiting`` states.  It deliberately does not provide a
CPUID value, ROM, firmware, reset-vector address, PMGR register, or guest code.
The release rules model the generic contract that a boot CPU is runnable after
reset and secondary CPUs remain held until an exact logical-id/MPIDR request.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


SCHEMA = 1
EXPECTED_COMPATIBLE = {"apple,hurricane-zephyr", "ARM,v8"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_tree(path: Path) -> list[dict[str, Any]]:
    raw = path.read_bytes()
    offset = 0
    nodes: list[dict[str, Any]] = []

    def u32() -> int:
        nonlocal offset
        if offset + 4 > len(raw):
            raise ValueError("truncated DeviceTree u32")
        value = struct.unpack_from("<I", raw, offset)[0]
        offset += 4
        return value

    def parse(parent: str, depth: int) -> None:
        nonlocal offset
        if depth > 128:
            raise ValueError("DeviceTree nesting is too deep")
        property_count, child_count = u32(), u32()
        if property_count > 4096 or child_count > 4096:
            raise ValueError("unreasonable DeviceTree node counts")
        props: dict[str, bytes] = {}
        for _ in range(property_count):
            if offset + 36 > len(raw):
                raise ValueError("truncated DeviceTree property header")
            name = raw[offset:offset + 32].split(b"\0", 1)[0].decode("ascii", "strict")
            offset += 32
            encoded_length = u32()
            length = encoded_length & 0x7FFFFFFF
            padded = (length + 3) & ~3
            if length > len(raw) - offset or padded > len(raw) - offset:
                raise ValueError(f"truncated DeviceTree property {parent}/{name}")
            props[name] = raw[offset:offset + length]
            offset += padded
        name = props.get("name", b"").split(b"\0", 1)[0].decode("utf-8", "replace") or "<root>"
        node_path = (parent + "/" + name).replace("//", "/")
        compatibles = [
            item.decode("ascii", "replace")
            for item in props.get("compatible", b"").split(b"\0")
            if item
        ]
        reg = props.get("reg", b"")
        reg_len = len(reg) - (len(reg) % 4)
        reg_words = list(struct.unpack("<" + "I" * (reg_len // 4), reg[:reg_len])) if reg_len else []
        cpu_id = None
        if len(props.get("cpu-id", b"")) >= 4:
            cpu_id = struct.unpack_from("<I", props["cpu-id"])[0]
        state = props.get("state", b"").split(b"\0", 1)[0].decode("ascii", "replace") or None
        impl = props.get("cpu-impl-reg", b"")
        impl_len = len(impl) - (len(impl) % 4)
        impl_words = list(struct.unpack("<" + "I" * (impl_len // 4), impl[:impl_len])) if impl_len else []
        nodes.append({
            "path": node_path,
            "compatible": compatibles,
            "reg_words_le": [f"0x{word:08x}" for word in reg_words],
            "cpu_id": cpu_id,
            "state": state,
            "cpu_impl_reg_words_le": [f"0x{word:08x}" for word in impl_words],
        })
        for _ in range(child_count):
            parse(node_path, depth + 1)

    parse("", 0)
    if offset != len(raw):
        raise ValueError(f"unparsed DeviceTree tail: {len(raw) - offset} bytes")
    return nodes


def cpu_nodes(device_tree: Path) -> list[dict[str, Any]]:
    nodes = [node for node in _read_tree(device_tree) if node["path"].startswith("/device-tree/cpus/cpu")]
    if len(nodes) != 3:
        raise ValueError(f"expected exactly three CPU nodes, found {len(nodes)}")
    for node in nodes:
        if set(node["compatible"]) != EXPECTED_COMPATIBLE:
            raise ValueError(f"unexpected CPU compatible at {node['path']}: {node['compatible']}")
        if node["cpu_id"] is None or len(node["reg_words_le"]) != 1:
            raise ValueError(f"CPU identity is incomplete at {node['path']}")
        if int(node["reg_words_le"][0], 16) != node["cpu_id"]:
            raise ValueError(f"CPU reg/cpu-id mismatch at {node['path']}")
        if node["state"] not in {"running", "waiting"}:
            raise ValueError(f"CPU state is not a supported DT state at {node['path']}")
    return sorted(nodes, key=lambda node: node["cpu_id"])


@dataclass
class VCPU:
    logical_id: int
    mpidr_affinity: int
    device_tree_state: str
    state: str
    executed: int = 0
    release_count: int = 0


@dataclass
class Topology:
    cpus: list[VCPU]
    reset_vector: int | None = None
    events: list[str] = field(default_factory=list)

    @classmethod
    def from_nodes(cls, nodes: list[dict[str, Any]]) -> "Topology":
        # This is the generic affinity mapping for the fixture: DT logical 0/1/2
        # map to MPIDR Affinity0 0/1/2.  It is an explicit model assumption,
        # never a claim about an Apple reset register or undocumented MPIDR.
        cpus = [
            VCPU(
                logical_id=int(node["cpu_id"]),
                mpidr_affinity=int(node["cpu_id"]),
                device_tree_state=node["state"],
                state="runnable" if node["state"] == "running" else "held",
            )
            for node in nodes
        ]
        topology = cls(cpus=cpus)
        topology.reset()
        return topology

    def reset(self) -> None:
        self.events.append("reset")
        for cpu in self.cpus:
            cpu.state = "runnable" if cpu.logical_id == 0 else "held"
            cpu.executed = 0
            cpu.release_count = 0

    def _find(self, logical_id: int) -> VCPU | None:
        return next((cpu for cpu in self.cpus if cpu.logical_id == logical_id), None)

    def release_secondary(self, logical_id: int, mpidr_affinity: int) -> tuple[bool, str]:
        cpu = self._find(logical_id)
        if cpu is None:
            return False, "unknown logical CPU index"
        if cpu.mpidr_affinity != mpidr_affinity:
            return False, "MPIDR affinity does not match logical CPU index"
        if logical_id == 0:
            return False, "boot CPU is already released by reset"
        if cpu.state != "held":
            return False, "secondary CPU is not held"
        cpu.state = "runnable"
        cpu.release_count += 1
        self.events.append(f"release cpu{logical_id} mpidr={mpidr_affinity}")
        return True, "released"

    def execute(self, logical_id: int, mpidr_affinity: int) -> tuple[bool, str]:
        cpu = self._find(logical_id)
        if cpu is None:
            return False, "unknown logical CPU index"
        if cpu.mpidr_affinity != mpidr_affinity:
            return False, "MPIDR affinity does not match logical CPU index"
        if cpu.state != "runnable":
            return False, "CPU is held before release"
        cpu.executed += 1
        self.events.append(f"execute cpu{logical_id} mpidr={mpidr_affinity}")
        return True, "executed"


def run_fixture(device_tree: Path) -> dict[str, Any]:
    nodes = cpu_nodes(device_tree)
    topology = Topology.from_nodes(nodes)
    checks: list[dict[str, Any]] = []

    def check(name: str, passed: bool, detail: str) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    check(
        "initial_boot_only",
        [cpu.state for cpu in topology.cpus] == ["runnable", "held", "held"],
        "reset leaves cpu0 runnable and cpu1/cpu2 held",
    )
    before = [cpu.executed for cpu in topology.cpus]
    ok, detail = topology.execute(1, 1)
    check("secondary_does_not_execute_before_release", not ok and before == [cpu.executed for cpu in topology.cpus], detail)
    ok, detail = topology.release_secondary(3, 3)
    check("wrong_index_fails", not ok and all(cpu.state != "runnable" for cpu in topology.cpus[1:]), detail)
    ok, detail = topology.release_secondary(1, 2)
    check("wrong_affinity_fails", not ok and topology.cpus[1].state == "held", detail)
    ok, detail = topology.release_secondary(1, 1)
    released_one = ok and topology.cpus[1].state == "runnable"
    check("cpu1_exact_release", released_one, detail)
    ok, detail = topology.execute(1, 1)
    check("cpu1_executes_after_release", ok and topology.cpus[1].executed == 1, detail)
    ok, detail = topology.release_secondary(2, 2)
    check("cpu2_exact_release", ok and topology.cpus[2].state == "runnable", detail)
    ok, detail = topology.execute(2, 2)
    check("cpu2_executes_after_release", ok and topology.cpus[2].executed == 1, detail)
    topology.reset()
    check(
        "reset_reholds_secondaries",
        [cpu.state for cpu in topology.cpus] == ["runnable", "held", "held"]
        and [cpu.executed for cpu in topology.cpus] == [0, 0, 0],
        "cold reset clears execution and re-holds cpu1/cpu2",
    )

    return {
        "schema": SCHEMA,
        "scope": "offline authored generic AArch64 topology state machine; no Apple CPU model or guest execution",
        "target": {"board": "j120ap", "soc": "t8011", "device": "iPad7,1", "build": "21H461"},
        "evidence": {
            "deviceTree": {"path": str(device_tree.resolve()), "sha256": sha256(device_tree)},
            "cpuCompatible": sorted(EXPECTED_COMPATIBLE),
            "cpuCount": len(nodes),
            "dtStates": [node["state"] for node in nodes],
            "logicalIds": [node["cpu_id"] for node in nodes],
            "mpidrMapping": "fixture-only Affinity0 == cpu-id; not a claim about undocumented Apple MPIDR encoding",
            "resetVector": None,
        },
        "topology": [
            {
                "logicalId": cpu.logical_id,
                "mpidrAffinity": cpu.mpidr_affinity,
                "deviceTreeState": cpu.device_tree_state,
                "finalState": cpu.state,
                "executed": cpu.executed,
                "releaseCount": cpu.release_count,
            }
            for cpu in topology.cpus
        ],
        "checks": checks,
        "result": {
            "passed": all(check["passed"] for check in checks),
            "guestExecution": False,
            "appleFirmwareLoaded": False,
            "appleBootAuthorization": False,
            "productionMachineChanged": False,
            "cpuidModelled": False,
            "romOrFirmwareProvided": False,
        },
        "contradictions": [
            "The DT marks cpu0 running and cpu1/cpu2 waiting, but the public DT does not provide a reset-vector address.",
            "XNU public source proves the secondary reset-handler dispatch contract, not the T8011 PMGR/CPU release register semantics.",
            "cpu-impl-reg ranges identify implementation-register windows; they are not evidence of a CPU power-on or reset register.",
        ],
        "events": topology.events,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device-tree", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    receipt = run_fixture(args.device_tree)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "passed": receipt["result"]["passed"], "checks": len(receipt["checks"])}, indent=2))
    return 0 if receipt["result"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
