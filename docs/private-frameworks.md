# Private framework compatibility

Compatibility providers are registered by framework install name and exported
API in `dyld::DYLIB_LIST`, exactly like public frameworks. They must not depend
on a bundle identifier, app version or instruction address. An application
importing a supported API receives the same implementation as every other
application. An install-name alias is not an implementation of a framework.

ARM32 objects, pointers, Blocks and callbacks stay inside the guest runtime.
Native workers produce owned data or scalar events; the guest run loop delivers
notifications. Native public APIs are preferred where they provide the same
capability. A missing privileged service must not be reported as successful.

## Current media provider

`Celestial.framework/AVSystemController` has a per-environment singleton and
queries the active audio volume through the native public `AVAudioSession`.
The public guest `AVAudioSession.outputVolume` uses the same service.
Supported categories are explicit; inactive/ringer category queries fail
without overwriting output pointers. Native media-server-loss and output-volume
events are queued for guest notification delivery; no native audio callback
executes guest code. No system volume mutation or system-app entitlement is
emulated. Setting privileged attributes returns an NSError and failure.

CI compares the translated ARM32 output pointers with an independent native
AVAudioSession call, checks pointer guards and singleton identity, and injects a
native notification to check deferred, exactly-once guest delivery. These are
API tests, not evidence of a working Music or Videos application.

## Remaining Music iOS 9 dependencies

The original Music IPA's first null dereference comes from an absent FuseUI
notification import. Explicit notification data exports now have separate
framework providers. They support ordinary NSNotificationCenter name matching;
they do not implement each notification's producer. FuseUI view controllers and application coordination,
MediaPlayer library/playback, private cloud status, MediaPlayerUI and the store
and radio services remain incomplete. Celestial support does not resolve that
first failure. No blank placeholder UI or blanket zero-return private class
provider should be used to claim launch compatibility.

Other built-in applications require their own actual regression samples. Shared
providers make each implemented API reusable; they do not establish that all
versions or all system applications work.

## Reference and weak linking

The official 13F69 ARMv7 reference contains a Music executable byte-identical to
the original test IPA. Public download hashes and extracted-file receipts are in
`private-media-reference.json`. Only API literal values and dependency install
names are included in the project; executable framework code and assets remain
local, read-only analysis inputs.

`MSVWeakLinkStringConstant` resolves an actual guest NSString data export in the
named supported framework and its declared dependencies. It preserves canonical
object identity with static imports, returns nil for absent frameworks/symbols,
and never passes a host object to ARM32 code. The reference implementation's
argument order is a C symbol name followed by an NSString framework name.

The original Music run on 7fc651d now gets through delegate initialization and
enters `application:didFinishLaunchingWithOptions:`. It still produces no guest
UI frame and crashes on an absent AVFoundation data export at 0x15d70. The
existing upstream unimplemented-function fallback is also observed for Music's
DOM/view factory and image registration functions. Those warnings are unresolved
implementation gaps; no actual factory initialization or working UI is claimed.
