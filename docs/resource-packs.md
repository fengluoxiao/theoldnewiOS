# Application resource packs

Long-press an application, open its settings and import a ZIP or folder. Select
the directory containing `Library` or `System/Library`, rather than the nested
support directory itself. Files are copied to the host's private Application
Support directory off the UI thread. The selection is saved per imported IPA;
launch restores the preceding process environment when that application exits.
Replacing/removing a resource pack deletes its imported copy, not the original
chosen file or application saves.

Guest paths preserve their original layout. A tree such as
`Library/SomeSupport/manifest.json` is exposed as
`/Library/SomeSupport/manifest.json`. Imported data is read-only and cannot
replace native host libraries or the guest sandbox. ZIP traversal, duplicate
files, symbolic links, unsupported roots and excessive size/count/depth fail
the import; a failed replacement preserves the preceding selection.

Foundation's Library search distinguishes user, local and system domains.
Other search-directory domains remain incomplete. This data facility is
independent of application or version names.

StoreKitUI's application controller now resolves the delegate's actual
`bundledUpdatableAssetsManifestURL`, parses its JSON and reads its `main`
script through the guest filesystem. Script execution uses sandboxed native
JavaScriptCore without JIT entitlements or guest machine-code compilation.
Exceptions propagate through `application:didFailToLoadWithError:`. The
controller retains queued load blocks and fires them only after actual document
text, images or controls are installed in guest UIKit. Empty/background-only
documents do not satisfy that condition.

The shared client context now has XML DOM/events/navigation, a subset of CSS
and guest UIKit document controls. Public MediaPlayer queries, permission and
player controls use native iOS services. The simplified Music local-library
documents have been removed because they did not reproduce the requested
original native interface. Original Music controllers, store/cloud documents
and private native-view factories are not yet verified.
Full ITML/CSS, login and purchase services remain incomplete. New source awaits
iOS27 compilation and original-application review; importing resources or
evaluating JavaScript alone is not proof of a working application. No original
Apple resources are committed to this public repository.

Windows import checks provide local file/ABI evidence only. The native iOS27
suite separately tests resource import/read-only paths, Foundation domains,
actual JavaScript state/lifecycle/exceptions and guest manifest-to-script
loading. Device picker/settings UI and original Music require their own
native application evidence.

The in-progress original-framework path accepts a manifest at
`System/Library/dyld/OldNewiOSFrameworks.plist`, whose `Images` array contains
exact cache install paths, alongside `dyld_shared_cache_armv7` in the same
directory. Only listed images reachable from the application's imports are
selected. It maps the source privately as non-executable guest data and
interprets ARM32 instructions; it does not boot a system, use JIT or compile
guest AOT code. Imported data is bounded to 1 GiB and copied as a stream. A
manifest/cache being accepted is not proof that its framework APIs or UI work.
