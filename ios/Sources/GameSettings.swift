import Foundation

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
            "OLDNEWIOS_LAUNCH_OPTIONS": runtimeOptions.isEmpty ? nil : runtimeOptions.joined(separator: " "),
            "OLDNEWIOS_GAME_CENTER_MODE": gameCenter == .localPlayer ? "local" : nil,
            "OLDNEWIOS_PRESENT_RESOLUTION": nativeResolution.map { $0 ? "native" : "standard" },
            "OLDNEWIOS_RESOURCE_ROOT": resourcePackID.flatMap { ResourcePackStore.url(for: $0)?.path }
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
