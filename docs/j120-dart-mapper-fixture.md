# J120 DART mapper fixture

The archived Windows native fixture at
`D:/OldNewiOS/outputs/firmware-research/j120-native-work-20261225-v4/qemu-smoke-dart-mapper-v1/`
contains three positive runs (exit 0 and one success marker each) and one
negative run that omits the stop condition (exit 1, no marker). Its validator
binds the executable, machine list, DT geometry, source snapshot and run
metadata.

It exercised the generic QEMU DART model for `dart-disp0`, `dart-ave` and
`dart-apcie0`: SID0 reset, invalid TTBR faults, two-level 4 KiB page walks,
invalid PTE faults, W1C status clearing and cold reset. The positive page walk
keeps a nonzero page offset (`IOVA 0x24`, L1[0] to L2[0], final PTE to 0x3000);
the missing-page case uses `0x1024` and hits invalid L2[1]. Only APCIE0's DT IRQ271
is connected to the AIC. disp0's 157/158 and AVE's 176/175 are intentionally
unrouted because the model exposes one output and the DT lists two; no route is
inferred.

The receipt is peripheral-only evidence. It does not model T8011/Hurricane,
load Apple firmware, verify IMG4/IM4M, run a guest or prove SpringBoard/touch.
The capability manifest accepts its three DT nodes as fixture evidence while
keeping the launch gate blocked.
