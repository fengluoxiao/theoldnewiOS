import Foundation

/// One of the emulator cores shipped inside the app.
///
/// The cores are forks of each other and export the same symbols, so they can
/// never be linked into one binary. Each is built as a dylib in
/// `touchHLE.app/Frameworks` instead, and the one a game needs is loaded with
/// `dlopen` when that game starts.
enum CoreKind: String, CaseIterable, Identifiable {
    case interpreter = "oldnewios"
    var id: String { rawValue }
    var displayName: String { "OldNewiOS" }
    var version: String { "0.1.0" }
    var summary: String { "Compatibility for older 32-bit iPhone apps." }
    var defaultOptionsFileName: String { "touchHLE_default_options.txt" }
    fileprivate var libraryName: String { "liboldnewios_core.dylib" }
    fileprivate var libraryURL: URL? {
        Bundle.main.privateFrameworksURL?.appendingPathComponent(libraryName)
    }
    var isAvailable: Bool {
        guard let libraryURL else { return false }
        return FileManager.default.fileExists(atPath: libraryURL.path)
    }
    static var installed: [CoreKind] { allCases.filter(\.isAvailable) }
}

/// A loaded core dylib and the entry points looked up inside it.
final class EmulatorCore {
    typealias RunGame = @convention(c) (
        UnsafePointer<CChar>?, Int32, Int32, Int32, Int32
    ) -> Int32
    typealias MetadataCreate = @convention(c) (UnsafePointer<CChar>?) -> OpaquePointer?
    typealias MetadataString = @convention(c) (OpaquePointer?) -> UnsafePointer<CChar>?
    typealias MetadataNumber = @convention(c) (OpaquePointer?) -> UInt32
    typealias MetadataBytes = @convention(c) (OpaquePointer?) -> UnsafePointer<UInt8>?
    typealias MetadataFree = @convention(c) (OpaquePointer?) -> Void
    typealias RequestExit = @convention(c) () -> Void
    typealias CurrentFPS = @convention(c) () -> Float
    typealias PresentedFrames = @convention(c) () -> UInt32
    typealias ImportResourcePack = @convention(c) (UnsafePointer<CChar>?, UnsafePointer<CChar>?, UnsafeMutablePointer<CChar>?, Int) -> Int32

    let kind: CoreKind
    let runGame: RunGame
    let metadataCreate: MetadataCreate
    let metadataDisplayName: MetadataString
    let metadataBundleIdentifier: MetadataString
    let metadataOrientationCapabilities: MetadataNumber
    let metadataIconRGBA: MetadataBytes
    let metadataIconWidth: MetadataNumber
    let metadataIconHeight: MetadataNumber
    let metadataFree: MetadataFree
    let requestExit: RequestExit
    let currentFPS: CurrentFPS
    let presentedFrames: PresentedFrames
    private let importResourcePack: ImportResourcePack
    private let importSystemResourcePack: ImportResourcePack?

    func importResources(from source: URL, to destination: URL) throws -> Int {
        var error = [CChar](repeating: 0, count: 2048)
        let capacity = error.count
        let count = source.path.withCString { sourcePath in
            destination.path.withCString { target in importResourcePack(sourcePath, target, &error, capacity) }
        }
        guard count >= 0 else { throw NSError(domain: "ResourcePack", code: 2, userInfo: [NSLocalizedDescriptionKey: String(cString: error)]) }
        return Int(count)
    }

    func importSystemResources(from source: URL, to destination: URL) throws -> Int {
        guard let importer = importSystemResourcePack else {
            throw NSError(domain: "ResourcePack", code: 4, userInfo: [NSLocalizedDescriptionKey: "此内核版本不支持系统资源包"])
        }
        var error = [CChar](repeating: 0, count: 2048)
        let capacity = error.count
        let count = source.path.withCString { path in
            destination.path.withCString { target in importer(path, target, &error, capacity) }
        }
        guard count >= 0 else { throw NSError(domain: "ResourcePack", code: 2, userInfo: [NSLocalizedDescriptionKey: String(cString: error)]) }
        return Int(count)
    }

    /// Cores are never unloaded: a core that has run a game leaves SDL and its
    /// audio and CPU state behind it, and there is nothing to gain from
    /// reclaiming the mapping.
    private static var loaded: [CoreKind: EmulatorCore] = [:]

    /// The core currently running a game, if any. The exit button and the FPS
    /// counter have to talk to this one rather than the default.
    private(set) static var running: EmulatorCore?
    private(set) static var lastPresentedFrames: UInt32?

    static func load(_ kind: CoreKind) throws -> EmulatorCore {
        if let core = loaded[kind] { return core }
        let core = try EmulatorCore(kind: kind)
        loaded[kind] = core
        return core
    }

    static func withRunning<T>(_ core: EmulatorCore, _ body: () -> T) -> T {
        running = core
        setenv("TOUCHHLE_DEFAULT_OPTIONS_FILE", core.kind.defaultOptionsFileName, 1)
        defer {
            lastPresentedFrames = core.presentedFrames()
            running = nil
        }
        return body()
    }

    private init(kind: CoreKind) throws {
        guard let libraryURL = kind.libraryURL else {
            throw CoreLoadError(kind: kind, reason: "the app bundle has no Frameworks folder")
        }

        // RTLD_LOCAL keeps the core's symbols out of the global namespace, so
        // loading a second core later cannot shadow the first one's.
        guard let handle = dlopen(libraryURL.path, RTLD_NOW | RTLD_LOCAL) else {
            let reason = dlerror().map { String(cString: $0) } ?? "unknown error"
            throw CoreLoadError(kind: kind, reason: reason)
        }

        func symbol<T>(_ name: String, as type: T.Type = T.self) throws -> T {
            guard let address = dlsym(handle, name) else {
                throw CoreLoadError(kind: kind, reason: "\(name) is missing")
            }
            return unsafeBitCast(address, to: type)
        }

        self.kind = kind
        runGame = try symbol("touchhle_ios_run_game")
        metadataCreate = try symbol("touchhle_ios_game_metadata_create")
        metadataDisplayName = try symbol("touchhle_ios_game_metadata_display_name")
        metadataBundleIdentifier = try symbol("touchhle_ios_game_metadata_bundle_identifier")
        metadataOrientationCapabilities =
            try symbol("touchhle_ios_game_metadata_orientation_capabilities")
        metadataIconRGBA = try symbol("touchhle_ios_game_metadata_icon_rgba")
        metadataIconWidth = try symbol("touchhle_ios_game_metadata_icon_width")
        metadataIconHeight = try symbol("touchhle_ios_game_metadata_icon_height")
        metadataFree = try symbol("touchhle_ios_game_metadata_free")
        requestExit = try symbol("touchhle_ios_request_exit")
        currentFPS = try symbol("touchhle_ios_current_fps")
        presentedFrames = try symbol("touchhle_ios_presented_frames")
        importResourcePack = try symbol("oldnewios_import_resource_pack")
        importSystemResourcePack = try? symbol("oldnewios_import_system_resource_pack")
    }
}

struct CoreLoadError: LocalizedError {
    let kind: CoreKind
    let reason: String

    var errorDescription: String? {
        "The \(kind.displayName) core could not be loaded: \(reason)"
    }
}

/// Which core runs which game.
///
/// A game that only works on one core should stay on it, so the choice is per
/// game, keyed by the guest app's bundle identifier, with a global default for
/// everything that has never been set.
enum CoreSelection {
    private static let defaultCoreKey = "defaultCore"
    private static let overridesKey = "coreOverrides"

    static var defaultKind: CoreKind {
        get { kind(forStoredDefault: UserDefaults.standard.string(forKey: defaultCoreKey)) }
        set { UserDefaults.standard.set(newValue.rawValue, forKey: defaultCoreKey) }
    }

    /// Resolves a stored default. Views pass the value they read through
    /// `@AppStorage` so that SwiftUI redraws them when it changes.
    static func kind(forStoredDefault stored: String?) -> CoreKind {
        if let stored, let kind = CoreKind(rawValue: stored), kind.isAvailable {
            return kind
        }
        return CoreKind.installed.first ?? .interpreter
    }

    static func kind(forBundleIdentifier bundleIdentifier: String?) -> CoreKind {
        guard let bundleIdentifier,
              let stored = overrides[bundleIdentifier],
              let kind = CoreKind(rawValue: stored),
              kind.isAvailable
        else {
            return defaultKind
        }
        return kind
    }

    /// `nil` means "follow the default".
    static func override(forBundleIdentifier bundleIdentifier: String?) -> CoreKind? {
        guard let bundleIdentifier, let stored = overrides[bundleIdentifier] else { return nil }
        return CoreKind(rawValue: stored)
    }

    static func setOverride(_ kind: CoreKind?, forBundleIdentifier bundleIdentifier: String?) {
        guard let bundleIdentifier else { return }
        var overrides = self.overrides
        overrides[bundleIdentifier] = kind?.rawValue
        UserDefaults.standard.set(overrides, forKey: overridesKey)
    }

    private static var overrides: [String: String] {
        UserDefaults.standard.dictionary(forKey: overridesKey) as? [String: String] ?? [:]
    }
}
