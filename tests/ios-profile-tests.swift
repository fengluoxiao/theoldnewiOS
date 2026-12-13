import Foundation

@main
enum ProfileTests {
    static func main() throws {
        let suite = "OldNewiOSProfileTests." + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(1, forKey: "orientation")
        let store = GameProfileStore(defaults: defaults)
        var a = GameLaunchProfile()
        a.orientation = 2
        a.scaleHack = 3
        a.networkAccess = true
        a.gameCenter = .localPlayer
        a.frameLimit = .thirty
        a.screen = .widescreen
        a.nativeResolution = true
        a.resourcePackID = UUID().uuidString
        a.resourcePackName = "SharedUI.zip"
        store.save(a, for: "Same Game 1.0.ipa")
        var b = GameLaunchProfile()
        b.orientation = 4
        b.networkAccess = false
        b.nativeResolution = false
        store.save(b, for: "Same Game 2.0.ipa")
        precondition(GameProfileStore(defaults: defaults).load("Same Game 1.0.ipa") == a)
        precondition(store.load("Same Game 2.0.ipa") == b)
        precondition(defaults.integer(forKey: "orientation") == 1)
        let oldOptions = getenv("OLDNEWIOS_LAUNCH_OPTIONS").map { String(cString: $0) }
        let oldCenter = getenv("OLDNEWIOS_GAME_CENTER_MODE").map { String(cString: $0) }
        let oldResolution = getenv("OLDNEWIOS_PRESENT_RESOLUTION").map { String(cString: $0) }
        let oldResources = getenv("OLDNEWIOS_RESOURCE_ROOT").map { String(cString: $0) }
        var legacyJSON = try JSONSerialization.jsonObject(with: JSONEncoder().encode(a)) as! [String: Any]
        legacyJSON["importedMusic"] = false
        legacyJSON.removeValue(forKey: "nativeResolution")
        legacyJSON.removeValue(forKey: "resourcePackID")
        legacyJSON.removeValue(forKey: "resourcePackName")
        defaults.set(try JSONSerialization.data(withJSONObject: legacyJSON), forKey: "gameLaunchProfile.v1.legacy.ipa")
        var legacy = a
        legacy.nativeResolution = nil
        legacy.resourcePackID = nil
        legacy.resourcePackName = nil
        precondition(store.load("legacy.ipa") == legacy, "adding output resolution must preserve old saved settings")
        a.withRuntimeEnvironment {
            precondition(String(cString: getenv("OLDNEWIOS_RESOURCE_ROOT")!) == ResourcePackStore.url(for: a.resourcePackID!)!.path)
            precondition(String(cString: getenv("OLDNEWIOS_PRESENT_RESOLUTION")!) == "native")
            precondition(String(cString: getenv("OLDNEWIOS_GAME_CENTER_MODE")!) == "local")
            precondition(String(cString: getenv("OLDNEWIOS_LAUNCH_OPTIONS")!).contains("--device-family=iphone-5"))
            b.withRuntimeEnvironment {
                precondition(getenv("OLDNEWIOS_RESOURCE_ROOT") == nil)
                precondition(String(cString: getenv("OLDNEWIOS_PRESENT_RESOLUTION")!) == "standard")
                precondition(getenv("OLDNEWIOS_GAME_CENTER_MODE") == nil)
                precondition(String(cString: getenv("OLDNEWIOS_LAUNCH_OPTIONS")!) == b.runtimeOptions.joined(separator: " "))
            }
            precondition(String(cString: getenv("OLDNEWIOS_GAME_CENTER_MODE")!) == "local")
            precondition(String(cString: getenv("OLDNEWIOS_PRESENT_RESOLUTION")!) == "native")
        }
        precondition(getenv("OLDNEWIOS_LAUNCH_OPTIONS").map { String(cString: $0) } == oldOptions)
        precondition(getenv("OLDNEWIOS_GAME_CENTER_MODE").map { String(cString: $0) } == oldCenter)
        precondition(getenv("OLDNEWIOS_PRESENT_RESOLUTION").map { String(cString: $0) } == oldResolution)
        precondition(getenv("OLDNEWIOS_RESOURCE_ROOT").map { String(cString: $0) } == oldResources)
        store.remove("Same Game 1.0.ipa")
        precondition(store.load("Same Game 1.0.ipa") == GameLaunchProfile())
        precondition(store.load("Same Game 2.0.ipa") == b)
        defaults.set(Data([255,0]), forKey: "gameLaunchProfile.v1.corrupt.ipa")
        precondition(store.load("corrupt.ipa") == GameLaunchProfile())
        print("[PROFILE-MODEL-TEST] persistent per-import isolation, global inheritance, nested launch cleanup, reset and corrupt-data recovery passed")
    }
}
