# Andarium adapter fixture on iOS 27 Simulator

The repository workflow `.github/workflows/andarium-host-check.yml` builds and
launches a standalone Simulator-only host under the `xcode-27` runner. It keeps
the exact pinned `KernariumRuntimeLoader.h` and `KernariumRuntime.h` API
headers but links an explicitly authored in-process test loader in place of the
real runtime. The main production `ONFAndariumRuntime` adapter remains the
Objective-C++ code that is compiled into the test executable. The test-only
factory is guarded by both a fixture build flag and `TARGET_OS_SIMULATOR`; the
same flag makes that file refuse to compile for `iphoneos`.

To run it manually on an Apple Silicon Mac with Xcode 27 and its iOS 27
Simulator runtime, first clone the public source at the workflow's pinned
commit. The two output directory names must not already exist:

```sh
git clone --no-checkout https://github.com/imxieyi/Kernarium.git /tmp/onf-kernarium
git -C /tmp/onf-kernarium checkout --detach 68f954512524ad797966eaffb8b9eb6517384f74
python3 -B scripts/firmware/andarium_simulator_fixture.py \
  --loader-source /tmp/onf-kernarium/GuestHost/Sources \
  --work /tmp/onf-andarium-simulator-work \
  --evidence /tmp/onf-andarium-simulator-evidence
```

The script compiles the host adapter and authored loader as an iOS 27 Simulator
app, runs it using `simctl`, and uses an independently compiled macOS pixel
oracle on real Simulator screenshots. It waits for the first frame, verifies
that one normalized adapter touch advances a red Metal display to green, then
requests Stop and checks the synchronization result, stop return, callback,
view teardown, storage path isolation and new-run refusal ordering. Before
showing the frame, the fixture submits a host Metal compute command and checks
all 64 result words. It also exercises the host settings' battery conversion
with known and unknown input values and records whether UIKit returned a
battery reading in the Simulator. Synthetic error inputs check that the host
distinguishes exhausted JIT address space from a guest reset or engine fault,
and distinguishes a connected panel from one that previously received a frame.
These status checks do not execute or authorize device JIT.

The screenshots and receipts establish host behavior in the Simulator only.
They do not establish guest vGPU, guest battery sync, guest Android or iOS/XR
startup, Apple restore authorization, physical-device operation or memory
entitlement access. No IPA is created.
