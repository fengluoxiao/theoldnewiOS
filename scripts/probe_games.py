#!/usr/bin/env python3
"""Execute pinned ARM32 guest fixtures under Xvfb, retaining logs and frames."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "build/runtime"
OUT = ROOT / "build/guest-probes"
CASES = [
    ("Touch_and_Go_v1.1.ipa", "d734c39a7e3ea791c225b835dcf40676e661f5f2808078d5426a82038ecbff16"),
    ("Touch_and_Go_LITE_v1.2.ipa", "9e6e9bd40fcbaf8a6375b5429651bfb498e63f97ccd9ee1d9c43731f9228f77d"),
]
ANGRY_BIRDS = (
    "AngryBirds1.0.ipa",
    "34015568a02ec395da034b8d031764a9c439dbf89d8f8830fca966abf0ccb89c",
    "https://archive.org/download/angry-birds-1.0_202602/AngryBirds1.0.ipa",
)
ANGRY_BIRDS_CASES = [
    ANGRY_BIRDS,
    (
        "AngryBirds1.2.0.ipa",
        "b56f28f22a7cafa41f933e148707d1f2195aa0ecf2dd42e002ac191140761d85",
        "https://archive.org/download/Angry_Birds_1.2.0_ios_3.0/Angry_Birds_1.2.0_ios_3.0.ipa",
    ),
    (
        "AngryBirds1.4.0.ipa",
        "4152fc868d60d49b0ce1f010d24693f190f328165fb34b9d9f48928f07778b17",
        "https://archive.org/download/Angry_Birds_1.4.0_ios_3.0_1757319711/Angry_Birds_1.4.0_ios_3.0.ipa",
    ),
]
ANGRY_BIRDS_IOS6 = (
    "AngryBirds5.1.0.ipa",
    "e149aa90263ddf83b5e13708886a335b565c9ff2572bf56e8a727272548702a4",
    "https://archive.org/download/Angry_Birds_5.1.0_ios_6.0/Angry_Birds_5.1.0_ios_6.0.ipa",
)
ANGRY_BIRDS_15 = (
    "AngryBirds1.5.3.ipa",
    "14491d45d3d5579b7fb9a00b349016a7954adf69ade8d508190f17113c37dd26",
    "https://archive.org/download/angry-birds-1.1.0_202208/Angry%20Birds-v1.5.3-%28Clutch-1.3%29.ipa",
)
ANGRY_BIRDS_CASES.append(ANGRY_BIRDS_15)


def send_input(process, action, folder, index):
    """Replay ordinary SDL mouse input; this does not change guest state/code."""
    windows = subprocess.check_output(
        ["xdotool", "search", "--onlyvisible", "--pid", str(process.pid)],
        text=True, timeout=5,
    ).splitlines()
    window = windows[0]
    geometry = dict(line.split("=", 1) for line in subprocess.check_output(
        ["xdotool", "getwindowgeometry", "--shell", window], text=True, timeout=5,
    ).splitlines() if "=" in line)
    width, height = int(geometry["WIDTH"]), int(geometry["HEIGHT"])

    def move(point):
        x, y = point
        assert 0 <= x <= 1 and 0 <= y <= 1
        subprocess.run(["xdotool", "mousemove", "--window", window,
                        str(min(width - 1, int(x * width))),
                        str(min(height - 1, int(y * height)))], check=True, timeout=5)

    move(action["start"])
    subprocess.run(["xdotool", "mousedown", "1"], check=True, timeout=5)
    try:
        if action["kind"] == "drag":
            start, end = action["start"], action["end"]
            # Allow at least one guest frame to observe the initial press;
            # otherwise frame-sampled games may first see an already-moved cursor.
            time.sleep(0.2)
            for step in range(1, 49):
                move([start[i] + (end[i] - start[i]) * step / 48 for i in (0, 1)])
                time.sleep(0.025)
            subprocess.run(["import", "-window", "root", str(folder / f"input-{index}-held.png")],
                           check=True, timeout=10)
        else:
            assert action["kind"] == "click"
            time.sleep(0.1)
    finally:
        subprocess.run(["xdotool", "mouseup", "1"], check=True, timeout=5)
    return {"action": action, "window": window, "size": [width, height]}


def probe(filename, digest, url=None, *, input_plans=None):
    folder = OUT / filename.removesuffix(".ipa")
    folder.mkdir(parents=True, exist_ok=True)
    raw = urllib.request.urlopen(
        url or "https://touchhle.org/app-archive/apps/TheGameCreators/" + filename,
        timeout=60,
    ).read()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise RuntimeError("Unexpected fixture checksum: " + filename)
    ipa = folder / filename
    ipa.write_bytes(raw)
    env = dict(os.environ, OLDNEWIOS_TRACE_CPU="1", LIBGL_ALWAYS_SOFTWARE="1",
               SDL_AUDIODRIVER="dummy", ALSOFT_DRIVERS="null")
    if input_plans:
        env["OLDNEWIOS_TRACE_VIEWS"] = "1"
    started = time.monotonic()
    with (folder / "console.log").open("wb") as log:
        process = subprocess.Popen(
            [str(Path(os.environ.get("CARGO_TARGET_DIR", str(RUNTIME / "target"))) / "release/touchHLE"), str(ipa),
             "--no-error-popup", "--print-fps", "--trace-gl-errors"],
            cwd=RUNTIME, stdout=log, stderr=subprocess.STDOUT, env=env,
        )
        snapshots, inputs = [], []
        actions = (input_plans or {}).get(filename, [])
        capture_times = {5, 15, 35, 60} if filename.startswith("AngryBirds") else {5, 15, 35}
        capture_times.update(action["seconds"] + delay for action in actions for delay in (2, 6))
        timeline = [(t, "capture", None) for t in capture_times]
        timeline.extend((action["seconds"], "input", action) for action in actions)
        for target, kind, action in sorted(timeline, key=lambda event: (event[0], event[1])):
            remaining = target - (time.monotonic() - started)
            if remaining > 0:
                time.sleep(remaining)
            if kind == "input":
                if process.poll() is not None:
                    break
                try:
                    inputs.append(send_input(process, action, folder, len(inputs)))
                except (subprocess.SubprocessError, AssertionError, IndexError, KeyError) as error:
                    inputs.append({"action": action, "error": str(error)})
                    break
                continue
            screenshot = folder / f"frame-{target}s.png"
            capture = subprocess.run(
                ["import", "-window", "root", str(screenshot)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10,
            )
            snapshots.append({"seconds": target, "capture_exit": capture.returncode,
                              "guest_exit": process.poll()})
            if process.poll() is not None:
                break
        exited = process.poll()
        if exited is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
    core_log = RUNTIME / "touchHLE_log.txt"
    if core_log.exists():
        (folder / "runtime.log").write_bytes(core_log.read_bytes())
    # Every fixture is a clean installation; one version's preferences/save
    # format must not change the next version's startup path. Keep the state
    # with its diagnostics instead of deleting it.
    sandbox = RUNTIME / "touchHLE_sandbox"
    if sandbox.exists():
        state_root = ROOT / "build/probe-state"
        state_root.mkdir(parents=True, exist_ok=True)
        sandbox.rename(state_root / filename.removesuffix(".ipa"))
    console = (folder / "console.log").read_text(errors="replace")
    gles_frame = "[EAGLContext presentRenderbuffer:] first call" in console
    uikit_frame = "[UIKIT-PRESENT] first guest UI frame" in console
    first_frame = gles_frame or uikit_frame
    render_loop = "frame 60 reached" in console
    fatal = any(marker in console for marker in (
        "Assertion failed:", "Guest execution stopped", "panicked at", "[INTERP-UNIMPL]"))
    input_ok = len(inputs) == len(actions) and all("error" not in item for item in inputs)
    passed = first_frame and render_loop and not fatal and exited is None and input_ok
    result = {"app": filename, "sha256": digest, "natural_exit": exited,
              "first_guest_frame": first_frame, "render_loop_reached_60": render_loop,
              "opengles_presented": gles_frame, "uikit_presented": uikit_frame,
              "run_loop_started": "Main NSRunLoop reached its first iteration" in console,
              "fatal_diagnostic": fatal, "startup_passed": passed,
              "inputs_sent": inputs,
              "input_delivery_passed": input_ok,
              "snapshots": snapshots, "capture_seconds": time.monotonic() - started}
    (folder / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    # The original apps remain downloadable from their source, not in CI logs.
    ipa.unlink()
    print(json.dumps(result), flush=True)
    print(console[-18000:], flush=True)
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", choices=["touch-and-go", "angry-birds", "angry-birds-matrix", "angry-birds-ios6", "angry-birds-15"], default="touch-and-go")
    parser.add_argument("--input-plan", type=Path, help="Fixture-specific clicks/drags; screenshots still require review")
    parser.add_argument("--manifest", type=Path, help="Local fixture list: file, sha256, path; uses the same runtime and criteria")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cases = {
        "touch-and-go": CASES,
        "angry-birds": [ANGRY_BIRDS],
        "angry-birds-matrix": ANGRY_BIRDS_CASES,
        "angry-birds-ios6": [ANGRY_BIRDS_IOS6],
        "angry-birds-15": [ANGRY_BIRDS_15],
    }[args.app]
    plans = json.loads(args.input_plan.read_text()) if args.input_plan else None
    if args.manifest:
        fixtures = json.loads(args.manifest.read_text(encoding="utf-8"))
        results = [probe(case["file"], case["sha256"], Path(case["path"]).resolve().as_uri(), input_plans=plans) for case in fixtures]
    else:
        results = [probe(*case, input_plans=plans) for case in cases]
    if not all(results):
        raise SystemExit("Guest startup regression: inspect the captured logs and screenshots")
