# Third-party provenance

OldNewiOS is an unaffiliated derivative. The original emulator and iOS port
are the work of the projects below; this repository adds the interpreter-only
integration, fixes, packaging, checks and build workflow.

| Component | Source / revision | Use |
| --- | --- | --- |
| Applesauce, based on HyperHLE and touchHLE | https://github.com/0xjohnnydev/Applesauce at `e8e9d674a84903b14da0d9deb1dbe4f1dc735624` | `engine/` submodule; Mach-O, ABI, Objective-C, frameworks, rendering and iOS host |
| ARM interpreter from moleworld-dev | https://github.com/moleworld-dev/touchhle-arm-interpreter at `c3df30cc84f64c618f0fef234b1792c8d2bafa8a` | MPL-2.0 decoder sources in `runtime/src/cpu/interpreter/` |
| touchHLE | https://github.com/touchHLE/touchHLE | Original emulator architecture and code, MPL-2.0 source |
| HyperHLE | https://github.com/HyperHLE/HyperHLE | Compatibility work inherited through Applesauce |
| prost 0.13.5 | https://github.com/tokio-rs/prost | Apache-2.0 protobuf codec for legacy playback-event values |
| LZFSE | https://github.com/lzfse/lzfse at `88e2d2788b4021d0b2eb9fe2d97352ae9190f128` | Apple BSD-3-Clause decoder linked for QEMU's DMG block driver; its `LICENSE` is bundled in the IPA's `Licenses/` directory |

The interpreter is adapted from the **third-party fork**, not an assertion that
the official touchHLE tree contains this interpreter. Changes in this repository:

- Use the engine's actual memory and CPU state types.
- Remove game-address-specific fast paths, game-specific probes and external
  JIT-oracle tests. No guest binary is recompiled ahead of time.
- Handle zero instruction budgets without executing a guest instruction.
- Clear exclusive reservations when switching guest threads.
- Implement A32 word LDREX/STREX used by guest atomic primitives.
- Report unknown Thumb system operations instead of treating the whole region
  as a no-op.
- Stop on unsupported instructions instead of inheriting the JIT port's
  guessed returns to LR; record the exact last instruction address.
- Replace the Dynarmic adapter and omit its native dependency entirely.
- Derive the native host files under `ios/` from Applesauce's pinned iOS sources;
  remove JIT gating, debugger integration and alternate-core/JIT packaging.

All original MPL notices in derived Rust files are retained. The native host,
asset catalog, fonts and compatibility dylibs retain their upstream provenance.
The engine's source-level license is MPL-2.0; upstream describes its combined
binaries as GPL-3.0-or-later due to incorporated dependencies. Individual bundled
libraries and fonts have additional license files in their resource directories.

Native dependencies are pinned by the engine's gitlinks (including nested SDL).
Retrieve the corresponding sources using the commands in README.md, rather than
checking out moving default branches. Rust crate revisions are recorded in the
`Cargo.lock` uploaded with each build's diagnostics. The Action build manifest
records this repository's commit and the engine/interpreter revisions.

No Apple firmware, old system image, or commercial application is included in
the IPA produced by this project.
