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
replace the runtime libraries or the guest sandbox. ZIP traversal, duplicate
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
controller retains queued load blocks, but does not fire them or claim loading
succeeded before the document/view bindings exist.

Music remains incomplete: client-context/native JavaScript features, DOM and
view factories, navigation, media-library queries and playback still require
real implementations. JavaScript evaluation or importing resources alone is
not a working Music interface. No original Apple resources are committed.

Windows import checks provide local file/ABI evidence only. The native iOS27
suite separately tests resource import/read-only paths, Foundation domains,
actual JavaScript state/lifecycle/exceptions and guest manifest-to-script
loading. Device picker/settings UI and original Music require their own
native application evidence.
