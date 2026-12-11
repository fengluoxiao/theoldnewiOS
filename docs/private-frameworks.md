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

The original Music run on e16cf8d (public native batch 274, iOS27.2) gets through
delegate initialization, `application:didFinishLaunchingWithOptions:` and the
first main run-loop iteration. The previous missing AVFoundation data fault is
no longer present. Its 60-second observation has no fatal diagnostic, but no
guest frame or render loop either; reviewed screenshots remain black.

The recorded dispatches show `SKUIMutableApplicationControllerOptions.alloc`
and `MusicApplicationController.alloc` returning nil from the upstream missing
class fallback. Consequently `initWithClientContextClass:options:`,
`evaluateBlockWhenLoaded:` and `loadApplicationWithOptions:` are sent to nil.
This is absent UI coordination, not successful loading. Read-only inspection
of the exact 13F69 reference confirms MusicApplicationController inherits
SKUIApplicationController and MusicClientContext inherits SKUIClientContext.
The shared application controller, context, options, document/resource loading,
view factory and actual media-library/playback behavior still require real
implementations. Synthesizing empty classes or firing a loaded callback before
resources/UI exist would not resolve these missing capabilities.

The existing upstream unimplemented-function fallback is also observed for
Music's DOM/view factory and image registration functions. No actual factory
initialization, working Music UI or all-system-app compatibility is claimed.

The subsequent 5db122d phone reports (iOS27.2.1) still have zero presented frames
and unimplemented application-controller/context factories. The retained report
also contains Camera and earlier games; those sections must not be assigned to
Music. The latest complete Music section ends with return-to-host, without a new
fatal diagnostic. StoreKitUI's application-options value classes now implement
their original defaults (local bootstrap false, full reload true, tab style0),
typed BOOL/int properties, immutable/mutable copy isolation and equality/hash.
They are real configuration containers, not UI coordinators or a working app.

Static inspection of the original delegate resolves the bundled manifest to
`/Library/MusicUISupport/manifest.json`, outside the original Music IPA. The
official reference's main `js/index.js` is1108260bytes, MD5 matches the manifest
8713e8e884603614e2bd0e8952ef3ae4 and SHA256
5ad535b1a9fe808a94f18d6645231f96eed743d92147a83a80d7a1cfe89e5454.
These files remain local read-only analysis inputs. Resources, script execution
and their view bindings remain necessary beyond notification/data exports.

## Pending document and public media implementation

The current source adds an XML DOM, event propagation, navigation/modal/tab
stacks and a limited CSS-to-guest-UIKit renderer. Stable control IDs preserve
text input focus across document updates; input reuses the existing native
keyboard bridge. Contexts read the real manifest and resources, and script
errors continue to reach the original failure delegate. Loaded callbacks wait
for actual controls rather than JavaScript evaluation alone.

The public MediaPlayer provider now delegates authorization, queries, grouping,
filtering, artwork and playback commands to native iOS27. Nil query results
remain unavailable, unsigned persistent IDs survive ARM32 and JavaScript
transport, and notifications enter the guest run loop. System and application
players have separate lifetimes. The previously injected local-library
documents have been removed: they were a replacement interface, not Apple's
original Music UI. The unmodified script does not create the My Music native
controllers, so successful script evaluation cannot certify Music launch.

These additions are not yet native build/application evidence. Full ITML/CSS,
native-view factories, service login/purchases and privileged cloud account
information remain incomplete. Existing black-screen receipts above describe
older commits and cannot certify this source. Original-resource verification
uses read-only private fixture access from the public Xcode27 job; the resource
payload is excluded from public artifacts and no private Actions job is needed.

Native observations of source 6a28c60 (run284, reproduced with the same
compiled host in run285) read the original manifest/script but exit without
presenting Music. PID-matched crash reports from both Music and the document
contract end at `JSC::sanitizeStackForVM`, during `JSContext` initialization
on a corosensei stack. Script creation, evaluation, configuration, document
snapshots and input/viewport calls now use the existing native parent-stack
bridge; VM destruction is queued on the native main run loop. This is a
shared calling-environment correction, not a Music/version/address bypass.
Run286 (8347641) confirms the initializer crash no longer occurs: native XML
and event contracts execute and the original Music script logs its version.
Music remains black after an actual missing `Device.capacity` error; its basic
document contract also exposes a Foundation transport mismatch. JSC integral
numbers arrive as plist reals, so integer-only node-ID parsing collapsed all
controls to ID0. The current renderer accepts exact safe integral reals for
node IDs/types/revisions; device capacities now use real native filesystem
attributes, app metadata comes from the guest bundle, and unknown subscription
eligibility has an explicit non-final state. These follow-up fixes still need
native UI/input and original-application verification.

## Native runner allocation fallback

The optional workflow input `native_after_package` reuses the allocated device
builder after the production IPA artifact is uploaded. Device build/check/cache
steps remain before the simulator stage. Simulator-only observers are added
after IPA publication; a digest check verifies the device IPA stays unchanged.
This mode avoids needing another hosted runner when the separate native job
fails allocation. Native API receipts and original-app screenshots still require
review, and application failures remain failures. The default separate jobs are
preserved when this input is false.

## Original native UI work in progress

The 13F69 cache contains MusicMyMusicViewController, MusicTabBarController and
their SKUI superclasses. The original script deliberately leaves library tabs
to these native controllers. A resource-only ZIP cannot supply their code.
Current source adds optional ARM32 cache-image loading from a resource pack:
private file-backed guest mappings, slide-v1 pointer relocation, reconstructed
host imports, and original image exports/classes/categories/constant strings.
Unlisted frameworks keep their translated providers. The cache source is never
mapped executable by the host, and guest code stays interpreted. This path
still needs native compilation and original-application validation; it is not
evidence that Music's original UI is working.

Class definitions are predeclared across images before imports are linked,
then all definitions are registered before inheritance reconciliation. The
runtime also removes objc4's low method-list flag bits from the stride. All
517 FuseUI, 1090 StoreKitUI and 138 MediaPlayerUI method lists inspected in
the reference use 0xF, meaning a 12-byte entry plus flags. Member reconciliation
now updates the contents of the guest offset cell with log2 alignment, rather
than moving the pointer to that cell. Native tests are required for these
shared ABI changes.

The e1fbf1a device log after media authorization reports ML3DatabaseErrorDomain
Code 7 (out of memory). No matching device crash report establishes the exact
termination cause. Queries now return item identities and fetch properties
on demand, with bounded caches; item-only queries avoid collection scans and
queue construction avoids enumerating the full library. Native media queries,
artwork, playback commands and permission requests use the native parent stack.
These are candidate corrections, not a confirmed fix for the reported crash.

Native run294 (1ad8f08) passes the cross-image metadata, mapping and actual
12/16-byte linker-stub execution tests. The original 13F69 StoreKitUI,
MediaPlayerUI and FuseUI images then load and execute their ARM32 code in
Music. Music still produces no guest UI frame: its original store bootstrap
reaches an unimplemented SSURLBag and waits on a completion semaphore. That
is an application failure, not a completed original-UI port.

The follow-up StoreServices provider adds URL-bag context snapshots, cache
identity/removal and independently owned asynchronous completion jobs. Missing
privileged URL-bag service data returns an explicit NSError and nil result,
including cancellation, rather than fake success or a missing callback. It
does not reproduce Apple's privileged store daemon, supply catalog endpoints,
claim account access, or establish original Music UI compatibility. Native
contract and original-application checks are still required for this follow-up.
