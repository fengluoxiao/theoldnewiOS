import Foundation
#if os(iOS)
import SwiftUI
import UniformTypeIdentifiers
#endif

/// Keys use the imported filename, not the container path or bundle ID.
/// Versions with the same bundle ID therefore keep independent profiles.
struct GameLaunchProfile: Codable, Equatable {
    enum Presentation: String, Codable { case automatic, composite, direct }
    enum Screen: String, Codable { case automatic, classic, retina, widescreen }
    enum Language: String, Codable { case automatic, chinese, english }
    enum GameCenter: String, Codable { case automatic, localPlayer }
    enum FrameLimit: String, Codable { case automatic, thirty, sixty }

    var orientation: Int?
    var scaleHack: Int?
    var networkAccess: Bool?
    var importedMusic: Bool?
    var analogTilt: Bool?
    var showFPS: Bool?
    var nativeResolution: Bool?
    var presentation: Presentation = .automatic
    var screen: Screen = .automatic
    var language: Language = .automatic
    var gameCenter: GameCenter = .automatic
    var frameLimit: FrameLimit = .automatic
    var textureFilterFix = false
    var preferGLES2 = false
    var resourcePackID: String?
    var resourcePackName: String?
    var systemResourceVariantID: String?

    var runtimeOptions: [String] {
        var options: [String] = []
        switch orientation {
        case 1: options.append("--lock-orientation=landscape-left")
        case 2: options.append("--lock-orientation=landscape-right")
        case 4: options.append("--lock-orientation=portrait")
        default: break
        }
        if let networkAccess { options.append(networkAccess ? "--allow-network-access" : "--deny-network-access") }
        if let analogTilt { options.append(analogTilt ? "--enable-analog-stick-tilt-controls" : "--disable-analog-stick-tilt-controls") }
        switch presentation {
        case .automatic: break
        case .composite: options += ["--force-composition", "--no-ios-es2-direct-present"]
        case .direct: options += ["--ios-es2-direct-present", "--no-force-composition"]
        }
        switch screen {
        case .automatic: break
        case .classic: options.append("--device-family=iphone-3gs")
        case .retina: options.append("--device-family=iphone-4")
        case .widescreen: options.append("--device-family=iphone-5")
        }
        switch language {
        case .automatic: break
        case .chinese: options.append("--preferred-languages=zh-Hans,en")
        case .english: options.append("--preferred-languages=en")
        }
        switch frameLimit {
        case .automatic: break
        case .thirty: options.append("--fps-limit=30")
        case .sixty: options.append("--fps-limit=60")
        }
        if textureFilterFix { options.append("--fix-texture-min-filter") }
        if preferGLES2 { options.append("--prefer-gles2-context") }
        return options
    }

    /// Restore the process environment after this guest exits. No preference
    /// file is rewritten and a profile cannot leak into the next game.
    func withRuntimeEnvironment<T>(_ body: () -> T) -> T {
        let values: [String: String?] = [
            "OLDNEWIOS_TRACE_UI_SUMMARY": (UserDefaults.standard.string(forKey: "remoteLogComputerIP") ?? "").isEmpty ? nil : "1",
            "OLDNEWIOS_IMPORTED_MUSIC_ROOT": (importedMusic ?? UserDefaults.standard.bool(forKey: "useImportedMusic")) ? FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("ImportedMusic").path : nil,
            "OLDNEWIOS_LAUNCH_OPTIONS": runtimeOptions.isEmpty ? nil : runtimeOptions.joined(separator: " "),
            "OLDNEWIOS_GAME_CENTER_MODE": gameCenter == .localPlayer ? "local" : nil,
            "OLDNEWIOS_PRESENT_RESOLUTION": nativeResolution.map { $0 ? "native" : "standard" },
            "OLDNEWIOS_RESOURCE_ROOT": resourcePackID.flatMap { ResourcePackStore.url(for: $0)?.path },
            "OLDNEWIOS_SYSTEM_RESOURCE_ROOT": SystemResourceStore.activeRoot(variantOverride: systemResourceVariantID)?.path
        ]
        let previous = values.keys.map { key in (key, getenv(key).map { String(cString: $0) }) }
        for (key, value) in values {
            if let value { setenv(key, value, 1) } else { unsetenv(key) }
        }
        defer {
            for (key, value) in previous {
                if let value { setenv(key, value, 1) } else { unsetenv(key) }
            }
        }
        return body()
    }
}

enum ResourcePackStore {
    static func remove(_ id: String?) {
        guard let id, let path = url(for: id) else { return }
        try? FileManager.default.removeItem(at: path)
    }
    static func url(for id: String) -> URL? {
        guard UUID(uuidString: id) != nil,
              let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first else { return nil }
        return base.appendingPathComponent("OldNewiOSResources", isDirectory: true).appendingPathComponent(id, isDirectory: true)
    }

    static func newDestination() throws -> (String, URL) {
        let id = UUID().uuidString
        guard let destination = url(for: id) else { throw NSError(domain: "ResourcePack", code: 1, userInfo: [NSLocalizedDescriptionKey: "无法创建资源目录"]) }
        try FileManager.default.createDirectory(at: destination.deletingLastPathComponent(), withIntermediateDirectories: true)
        return (id, destination)
    }
}

struct GameProfileStore {
    let defaults: UserDefaults
    init(defaults: UserDefaults = .standard) { self.defaults = defaults }
    private func key(_ filename: String) -> String { "gameLaunchProfile.v1." + filename }
    func load(_ filename: String) -> GameLaunchProfile {
        guard let data = defaults.data(forKey: key(filename)),
              let profile = try? JSONDecoder().decode(GameLaunchProfile.self, from: data)
        else { return GameLaunchProfile() }
        return profile
    }
    func save(_ profile: GameLaunchProfile, for filename: String) {
        if profile == GameLaunchProfile() { remove(filename); return }
        guard let data = try? JSONEncoder().encode(profile) else { return }
        defaults.set(data, forKey: key(filename))
    }
    func remove(_ filename: String) { defaults.removeObject(forKey: key(filename)) }
}

struct SystemResourceManifest: Codable {
    struct Variant: Codable, Identifiable {
        let identifier: String
        let osVersion: String
        let build: String
        let architecture: String
        var displayName: String?
        var id: String { identifier }
        var title: String { displayName ?? "iOS \(osVersion)（\(build)，\(architecture)）" }
    }
    let schemaVersion: Int
    let kind: String
    let name: String
    let variants: [Variant]
}

enum SystemResourceStore {
    struct Configuration: Codable {
        var packID: String
        var packName: String
        var selectedVariantID: String
    }
    private static let key = "systemResourcePack.v1"
    static var configuration: Configuration? {
        guard let data = UserDefaults.standard.data(forKey: key) else { return nil }
        return try? JSONDecoder().decode(Configuration.self, from: data)
    }
    static func save(_ value: Configuration?) {
        if let value, let data = try? JSONEncoder().encode(value) {
            UserDefaults.standard.set(data, forKey: key)
        } else { UserDefaults.standard.removeObject(forKey: key) }
    }
    static func url(for id: String) -> URL? {
        guard UUID(uuidString: id) != nil,
              let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first else { return nil }
        return base.appendingPathComponent("OldNewiOSSystemResources", isDirectory: true).appendingPathComponent(id, isDirectory: true)
    }
    static func newDestination() throws -> (String, URL) {
        let id = UUID().uuidString
        guard let destination = url(for: id) else { throw NSError(domain: "ResourcePack", code: 1, userInfo: [NSLocalizedDescriptionKey: "无法创建系统资源目录"]) }
        try FileManager.default.createDirectory(at: destination.deletingLastPathComponent(), withIntermediateDirectories: true)
        return (id, destination)
    }
    static func manifest(at root: URL) throws -> SystemResourceManifest {
        let data = try Data(contentsOf: root.appendingPathComponent("Library/OldNewiOS/SystemResources.plist"))
        let manifest = try PropertyListDecoder().decode(SystemResourceManifest.self, from: data)
        guard manifest.schemaVersion == 1, manifest.kind == "system", !manifest.variants.isEmpty,
              manifest.variants.allSatisfy({ $0.identifier.range(of: "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$", options: .regularExpression) != nil }) else {
            throw NSError(domain: "ResourcePack", code: 5, userInfo: [NSLocalizedDescriptionKey: "系统资源包清单无效"])
        }
        return manifest
    }
    static var installedManifest: SystemResourceManifest? {
        guard let config = configuration, let root = url(for: config.packID) else { return nil }
        return try? manifest(at: root)
    }
    static func activeRoot(variantOverride variantID: String?) -> URL? {
        guard let config = configuration, let root = url(for: config.packID), let manifest = try? manifest(at: root),
              let selected = manifest.variants.first(where: { $0.identifier == (variantID ?? config.selectedVariantID) }) else { return nil }
        let selectedRoot = root.appendingPathComponent("Library/OldNewiOS/SystemResources", isDirectory: true).appendingPathComponent(selected.identifier, isDirectory: true)
        var isDirectory: ObjCBool = false
        guard FileManager.default.fileExists(atPath: selectedRoot.path, isDirectory: &isDirectory), isDirectory.boolValue else { return nil }
        return selectedRoot
    }
    static func remove(_ id: String?) {
        guard let id, let root = url(for: id) else { return }
        try? FileManager.default.removeItem(at: root)
    }
}

#if os(iOS)
struct SystemResourceSettingsView: View {
    @State private var configuration = SystemResourceStore.configuration
    @State private var showingImporter = false
    @State private var importing = false
    @State private var message: String?
    private var manifest: SystemResourceManifest? { SystemResourceStore.installedManifest }
    private var selectedVersion: Binding<String> {
        Binding(get: { configuration?.selectedVariantID ?? "" }, set: { value in
            guard var updated = configuration else { return }
            updated.selectedVariantID = value
            SystemResourceStore.save(updated)
            configuration = updated
        })
    }
    private func importResources(_ result: Result<[URL], Error>) {
        guard case let .success(urls) = result, let source = urls.first else {
            if case let .failure(error) = result { message = error.localizedDescription }
            return
        }
        do {
            let core = try EmulatorCore.load(.interpreter)
            let (id, destination) = try SystemResourceStore.newDestination()
            importing = true
            DispatchQueue.global(qos: .userInitiated).async {
                let access = source.startAccessingSecurityScopedResource()
                defer { if access { source.stopAccessingSecurityScopedResource() } }
                var coordinationError: NSError?
                var outcome: Result<Int, Error> = .failure(NSError(domain: "ResourcePack", code: 3, userInfo: [NSLocalizedDescriptionKey: "无法读取所选资源"]))
                NSFileCoordinator().coordinate(readingItemAt: source, options: [], error: &coordinationError) { readable in
                    outcome = Result { try core.importSystemResources(from: readable, to: destination) }
                }
                if let coordinationError { outcome = .failure(coordinationError) }
                DispatchQueue.main.async {
                    importing = false
                    do {
                        let count = try outcome.get()
                        let manifest = try SystemResourceStore.manifest(at: destination)
                        guard let first = manifest.variants.first else { return }
                        let previous = configuration?.packID
                        let value = SystemResourceStore.Configuration(packID: id, packName: manifest.name, selectedVariantID: first.identifier)
                        SystemResourceStore.save(value)
                        configuration = value
                        SystemResourceStore.remove(previous)
                        message = "已导入 \(manifest.variants.count) 个系统版本，共 \(count) 个文件"
                    } catch {
                        SystemResourceStore.remove(id)
                        message = error.localizedDescription
                    }
                }
            }
        } catch { importing = false; message = error.localizedDescription }
    }
    var body: some View {
        Form {
            Section {
                if let configuration { Text(configuration.packName) }
                Button(importing ? "正在导入…" : "导入系统资源 ZIP 或文件夹") { showingImporter = true }
                if let manifest {
                    Picker("默认系统资源版本", selection: selectedVersion) {
                        ForEach(manifest.variants) { variant in Text(variant.title).tag(variant.identifier) }
                    }
                }
                if let message { Text(message).font(.footnote).foregroundStyle(.secondary) }
            } footer: {
                Text("共享框架、字体和系统资源只导入一次。启动时只加载所选系统版本；也可在单个应用设置中指定版本。资源导入不代表该版本所有应用已兼容。")
            }
            Section {
                Text("应用独占资源继续在应用的长按设置中导入。IPA 内已有文件优先保留。")
                    .font(.footnote).foregroundStyle(.secondary)
                if configuration != nil {
                    Button("移除系统资源包", role: .destructive) {
                        let previous = configuration?.packID
                        SystemResourceStore.save(nil)
                        configuration = nil
                        SystemResourceStore.remove(previous)
                    }
                }
            }
        }
        .disabled(importing)
        .navigationTitle("系统资源包")
        .fileImporter(isPresented: $showingImporter, allowedContentTypes: [.zip, .folder], allowsMultipleSelection: false, onCompletion: importResources)
        .interactiveDismissDisabled(importing)
    }
}
#endif
