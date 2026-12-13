import SwiftUI
import UniformTypeIdentifiers
import UIKit

// MARK: - iOS 15 compatibility
//
// Keep the native host usable on iOS 15+; CI targets the iOS 27 SDK.

/// `NavigationStack` on iOS 16+, `NavigationView` in stack style on iOS 15.
private struct TouchHLENavigationContainer<Content: View>: View {
    @ViewBuilder var content: () -> Content

    var body: some View {
        if #available(iOS 16.0, *) {
            NavigationStack(root: content)
        } else {
            NavigationView(content: content)
                // Without this iPads get the split-view presentation, which
                // this UI is not laid out for.
                .navigationViewStyle(.stack)
        }
    }
}

/// `ContentUnavailableView` on iOS 17+, a hand-rolled equivalent below it.
private struct TouchHLEEmptyState: View {
    let title: String
    let systemImage: String
    let description: String

    var body: some View {
        if #available(iOS 17.0, *) {
            ContentUnavailableView {
                Label(title, systemImage: systemImage)
            } description: {
                Text(description)
            }
        } else {
            VStack(spacing: 10) {
                Image(systemName: systemImage)
                    .font(.system(size: 48, weight: .medium))
                    .foregroundStyle(.secondary)
                Text(title)
                    .font(.title2.bold())
                Text(description)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
            }
            .padding(32)
        }
    }
}

extension View {
    /// `onChange(of:)` without tripping the iOS 17 two-parameter signature,
    /// which does not exist on iOS 15 or 16.
    @ViewBuilder
    func touchHLEOnChange<Value: Equatable>(
        of value: Value,
        perform action: @escaping (Value) -> Void
    ) -> some View {
        if #available(iOS 17.0, *) {
            onChange(of: value) { _, newValue in action(newValue) }
        } else {
            onChange(of: value, perform: action)
        }
    }
}

/// Interface and device orientations are mirrored for the landscape cases.
private func touchHLEDeviceOrientation(
    for mask: UIInterfaceOrientationMask
) -> UIDeviceOrientation? {
    if mask.contains(.landscapeLeft) {
        return .landscapeRight
    }
    if mask.contains(.landscapeRight) {
        return .landscapeLeft
    }
    if mask.contains(.portrait) {
        return .portrait
    }
    return nil
}

/// Ask UIKit to rotate. On iOS 16+ that is `requestGeometryUpdate` plus
/// `setNeedsUpdateOfSupportedInterfaceOrientations`. Neither exists on iOS 15,
/// where the only lever is the device orientation UIKit follows, so set that
/// and re-ask UIKit to rotate.
@MainActor
private func touchHLEApplyOrientation(
    _ mask: UIInterfaceOrientationMask,
    viewController: UIViewController?,
    scene: UIWindowScene?
) {
    if #available(iOS 16.0, *) {
        viewController?.setNeedsUpdateOfSupportedInterfaceOrientations()
        scene?.requestGeometryUpdate(.iOS(interfaceOrientations: mask))
    } else {
        // `UIDevice.orientation` is read-only in the public API, but UIKit
        // backs it with a settable property, and driving it is the only way to
        // start a rotation before iOS 16. `responds(to:)` keeps this a no-op
        // rather than a crash if that ever stops being true.
        let device = UIDevice.current
        if let deviceOrientation = touchHLEDeviceOrientation(for: mask),
           device.responds(to: NSSelectorFromString("setOrientation:")) {
            device.setValue(deviceOrientation.rawValue, forKey: "orientation")
        }
        UIViewController.attemptRotationToDeviceOrientation()
    }
}

/// Values stored in the "orientation" setting. These are the user's choice, not
/// the guest orientation codes the emulator takes — `launchOrientation` maps
/// between them.
private enum OrientationSetting {
    static let automatic = 0
    static let landscapeLeft = 1
    static let landscapeRight = 2
    // 3 is skipped on purpose: the emulator maps that one to --upside-down.
    static let portrait = 4
}

private struct GameFile: Identifiable {
    let url: URL
    let displayName: String
    let bundleIdentifier: String?
    let orientationCapabilities: UInt32
    let icon: UIImage?

    var id: String { url.path }

    func launchOrientation(
        override orientation: Int,
        currentInterfaceOrientation: UIInterfaceOrientation
    ) -> Int {
        let supportsPortrait = orientationCapabilities & 1 != 0
        let supportsLandscape = orientationCapabilities & 2 != 0
        // Which specific landscape direction (if only one) the app's Info.plist
        // declares, already translated to the native-host `orientation` launch
        // code (1 = DeviceOrientation::LandscapeLeft, 2 = ...Right — see
        // touchHLE::inspect_host_app). A landscape-only app that declares just
        // one of these must launch in that exact direction: guessing from
        // whichever way the phone physically happened to be held when Play was
        // tapped picks the wrong one about half the time.
        let wantsDeviceLandscapeLeft = orientationCapabilities & 4 != 0
        let wantsDeviceLandscapeRight = orientationCapabilities & 8 != 0
        // Explicit choices override both the physical orientation and bundle hints.
        let isExplicitLandscape = orientation == OrientationSetting.landscapeLeft
            || orientation == OrientationSetting.landscapeRight
        let isExplicitPortrait = orientation == OrientationSetting.portrait

        // Explicit per-game choices take precedence over bundle hints.
        if isExplicitLandscape { return orientation }
        if isExplicitPortrait { return 0 }
        if supportsPortrait && !supportsLandscape {
            return 0
        }
        if supportsLandscape && !supportsPortrait {
            if isExplicitLandscape {
                return orientation
            }
            // Some games advertise landscape but render portrait anyway —
            // Sword of Fargoal builds a 320x480 view — so allow forcing it.
            if isExplicitPortrait {
                return 0
            }
            if wantsDeviceLandscapeLeft != wantsDeviceLandscapeRight {
                return wantsDeviceLandscapeLeft ? 1 : 2
            }
            // The bundle declares both directions (or neither precisely) —
            // there's no single correct answer, so follow the device like a
            // real auto-rotating app would.
            return currentInterfaceOrientation == .landscapeRight ? 2 : 1
        }
        if isExplicitLandscape {
            return orientation
        }
        if isExplicitPortrait {
            return 0
        }
        switch currentInterfaceOrientation {
        case .landscapeLeft:
            return 1
        case .landscapeRight:
            return 2
        default:
            return 0
        }
    }
}

@MainActor
private final class GameLibrary: ObservableObject {
    @Published var games: [GameFile] = []
    @Published var importError: String?
    @Published var launchError: String?
    @Published var isLaunching = false

    let appsDirectory: URL

    /// The core used to read game metadata. Whichever core will actually run a
    /// game is loaded when it starts. If the default core cannot be loaded, any
    /// other core reports the same things, and a library with names and icons
    /// beats one without.
    private var metadataCore: EmulatorCore? {
        let preferred = CoreSelection.defaultKind
        if let core = try? EmulatorCore.load(preferred) {
            return core
        }
        return CoreKind.installed
            .filter { $0 != preferred }
            .lazy
            .compactMap { try? EmulatorCore.load($0) }
            .first
    }

    init() {
        let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        appsDirectory = documents.appendingPathComponent("touchHLE_apps", isDirectory: true)
        migrateLegacyNetworkSetting(in: documents)
        reload()
    }

    func reload() {
        do {
            try FileManager.default.createDirectory(
                at: appsDirectory,
                withIntermediateDirectories: true
            )
            games = try FileManager.default.contentsOfDirectory(
                at: appsDirectory,
                includingPropertiesForKeys: nil,
                options: [.skipsHiddenFiles]
            )
            .filter { ["ipa", "app"].contains($0.pathExtension.lowercased()) }
            .map(gameFile(from:))
            .sorted {
                $0.displayName.localizedCaseInsensitiveCompare($1.displayName) == .orderedAscending
            }
        } catch {
            importError = error.localizedDescription
        }
    }

    func importGame(from sourceURL: URL) {
        let hasAccess = sourceURL.startAccessingSecurityScopedResource()
        defer {
            if hasAccess {
                sourceURL.stopAccessingSecurityScopedResource()
            }
        }

        do {
            try FileManager.default.createDirectory(
                at: appsDirectory,
                withIntermediateDirectories: true
            )
            let destinationURL = uniqueDestination(for: sourceURL.lastPathComponent)
            try FileManager.default.copyItem(at: sourceURL, to: destinationURL)
            reload()
        } catch {
            importError = error.localizedDescription
        }
    }

    func delete(_ game: GameFile) {
        do {
            try FileManager.default.removeItem(at: game.url)
            GameProfileStore().remove(game.url.lastPathComponent)
            reload()
        } catch {
            importError = error.localizedDescription
        }
    }

    func launch(
        _ game: GameFile,
        scaleHack: Int,
        orientation: Int,
        networkAccess: Bool,
        analogTilt: Bool
    ) {
        start(
            game,
            scaleHack: scaleHack,
            orientation: orientation,
            networkAccess: networkAccess,
            analogTilt: analogTilt
        )
    }

    private func start(
        _ game: GameFile,
        scaleHack: Int,
        orientation: Int,
        networkAccess: Bool,
        analogTilt: Bool
    ) {
        let profile = GameProfileStore().load(game.url.lastPathComponent)
        let scaleHack = profile.scaleHack.flatMap { (1...4).contains($0) ? $0 : nil } ?? scaleHack
        let orientation = profile.orientation.flatMap { [0,1,2,4].contains($0) ? $0 : nil } ?? orientation
        let networkAccess = profile.networkAccess ?? networkAccess
        let analogTilt = profile.analogTilt ?? analogTilt
        let core: EmulatorCore
        do {
            core = try EmulatorCore.load(
                CoreSelection.kind(forBundleIdentifier: game.bundleIdentifier)
            )
        } catch {
            launchError = error.localizedDescription
            return
        }

        isLaunching = true
        print("[HOST-LAUNCH] \(game.displayName) file=\(game.url.lastPathComponent) scale=\(scaleHack)")

        DispatchQueue.main.asyncAfter(deadline: .now() + 0.12) { [weak self] in
            guard let self else { return }
            let launchOrientation = game.launchOrientation(
                override: orientation,
                currentInterfaceOrientation: TouchHLENativeHost.currentInterfaceOrientation
            )
            TouchHLENativeHost.hideHostWindow()
            TouchHLENativeHost.prepareGameControls(
                launchOrientation: launchOrientation,
                showFPSOverride: profile.showFPS
            ) { [weak self] in
                guard let self else { return }
                // Record the app that actually enters the core, rather than
                // relabelling retained logs while preparing its host surface.
                UserDefaults.standard.set(game.url.lastPathComponent, forKey: "lastLaunchedApp")
                let result = profile.withRuntimeEnvironment {
                    EmulatorCore.withRunning(core) {
                        game.url.path.withCString { path in
                            touchhle_ios_launch_game(
                                core.runGame,
                                path,
                                Int32(scaleHack),
                                Int32(launchOrientation),
                                networkAccess ? 1 : 0,
                                analogTilt ? 1 : 0
                            )
                        }
                    }
                }
                TouchHLENativeHost.hideGameControls()
                TouchHLENativeHost.restoreHostWindow()
                self.isLaunching = false
                if result != 0 {
                    self.launchError = self.launchFailureDescription(coreName: core.kind.displayName)
                }
            }
        }
    }

    private func launchFailureDescription(coreName: String) -> String {
        let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        for name in ["touchhle-host.log", "touchHLE_log.txt"] {
            guard let handle = try? FileHandle(forReadingFrom: documents.appendingPathComponent(name)) else {
                continue
            }
            defer { try? handle.close() }
            guard let length = try? handle.seekToEnd() else { continue }
            do {
                try handle.seek(toOffset: length > 16384 ? length - 16384 : 0)
                let data = try handle.readToEnd() ?? Data()
                let lines = String(decoding: data, as: UTF8.self).split(separator: "\n")
                if let cause = lines.reversed().first(where: {
                    $0.contains("touchHLE failed:") || $0.contains("Guest execution stopped at")
                        || $0.contains("Could not open IPA archive") || $0.contains("Assertion failed:")
                }) {
                    return "\(cause)\n\nThe full report is available in Diagnostics."
                }
            } catch {
                continue
            }
        }
        return "\(coreName) could not start this game. The diagnostic log has been saved in Files."
    }

    private func uniqueDestination(for fileName: String) -> URL {
        let original = appsDirectory.appendingPathComponent(fileName)
        guard FileManager.default.fileExists(atPath: original.path) else {
            return original
        }

        let source = URL(fileURLWithPath: fileName)
        let stem = source.deletingPathExtension().lastPathComponent
        let fileExtension = source.pathExtension
        var index = 2

        while true {
            let candidateName = fileExtension.isEmpty
                ? "\(stem) \(index)"
                : "\(stem) \(index).\(fileExtension)"
            let candidate = appsDirectory.appendingPathComponent(candidateName)
            if !FileManager.default.fileExists(atPath: candidate.path) {
                return candidate
            }
            index += 1
        }
    }

    private func gameFile(from url: URL) -> GameFile {
        let fallbackName = url.deletingPathExtension().lastPathComponent
        // Reading a game's name, icon and orientations does not run it, and the
        // cores all report the same things, so the default core does this for
        // the whole library rather than loading every core up front.
        guard let core = metadataCore,
              let metadata = url.path.withCString({ core.metadataCreate($0) })
        else {
            return GameFile(
                url: url,
                displayName: fallbackName,
                bundleIdentifier: nil,
                orientationCapabilities: 1,
                icon: nil
            )
        }
        defer { core.metadataFree(metadata) }

        let metadataDisplayName = core.metadataDisplayName(metadata)
            .map { String(cString: $0) } ?? fallbackName
        let displayName = preferredDisplayName(
            metadataName: metadataDisplayName,
            fallbackName: fallbackName
        )
        let bundleIdentifier = core.metadataBundleIdentifier(metadata)
            .map { String(cString: $0) }
        let orientationCapabilities = core.metadataOrientationCapabilities(metadata)

        return GameFile(
            url: url,
            displayName: displayName,
            bundleIdentifier: bundleIdentifier,
            orientationCapabilities: orientationCapabilities,
            icon: gameIcon(from: metadata, core: core)
        )
    }

    private func preferredDisplayName(metadataName: String, fallbackName: String) -> String {
        let metadataIsAbbreviated = metadataName.contains("...") || metadataName.contains("…")
        let fallbackIsComplete = !fallbackName.contains("...") && !fallbackName.contains("…")
        guard metadataIsAbbreviated, fallbackIsComplete else { return metadataName }

        return fallbackName.replacingOccurrences(of: "_", with: " ")
    }

    private func gameIcon(from metadata: OpaquePointer, core: EmulatorCore) -> UIImage? {
        let width = Int(core.metadataIconWidth(metadata))
        let height = Int(core.metadataIconHeight(metadata))
        guard width > 0,
              height > 0,
              let pixels = core.metadataIconRGBA(metadata)
        else {
            return nil
        }

        let data = Data(bytes: pixels, count: width * height * 4)
        guard let provider = CGDataProvider(data: data as CFData),
              let image = CGImage(
                width: width,
                height: height,
                bitsPerComponent: 8,
                bitsPerPixel: 32,
                bytesPerRow: width * 4,
                space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: [
                    CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue),
                    .byteOrder32Big
                ],
                provider: provider,
                decode: nil,
                shouldInterpolate: true,
                intent: .defaultIntent
              )
        else {
            return nil
        }

        return UIImage(cgImage: image)
    }

    private func migrateLegacyNetworkSetting(in documents: URL) {
        let defaults = UserDefaults.standard
        guard defaults.object(forKey: "networkAccess") == nil else { return }

        let legacyURL = documents.appendingPathComponent(".touchHLE_network_access")
        guard let value = try? String(contentsOf: legacyURL, encoding: .utf8) else { return }
        defaults.set(value.trimmingCharacters(in: .whitespacesAndNewlines) == "enabled", forKey: "networkAccess")
    }
}

private final class GameControlsWindow: UIWindow {
    var interactiveViews: [UIView] = []

    // Only `hitTest` may be overridden here. Overriding `point(inside:)` on a
    // UIWindow also changes how UIKit picks which window an event belongs to,
    // which stops *every* window in the scene (including the SDL game window)
    // from receiving touches. Letting `super.hitTest` do the work and merely
    // filtering the result keeps the pass-through behaviour without that.
    override func hitTest(_ point: CGPoint, with event: UIEvent?) -> UIView? {
        if rootViewController?.presentedViewController != nil {
            return super.hitTest(point, with: event)
        }
        guard let hitView = super.hitTest(point, with: event),
              interactiveViews.contains(where: { hitView === $0 || hitView.isDescendant(of: $0) })
        else {
            return nil
        }
        return hitView
    }
}

private final class GameControlsViewController: UIViewController {
    var showFPSOverride: Bool?
    var allowedOrientations: UIInterfaceOrientationMask = .portrait
    var onExit: (() -> Void)?
    private let launchStarted = Date()
    private let launchStatus = UILabel()
    private var loggedFirstFrame = false

    private(set) lazy var diagnosticsButton: UIButton = {
        let button = UIButton(type: .system)
        var configuration = UIButton.Configuration.gray()
        configuration.image = UIImage(systemName: "doc.text.magnifyingglass")
        configuration.cornerStyle = .capsule
        button.configuration = configuration
        button.accessibilityLabel = "Diagnostics"
        button.addTarget(self, action: #selector(showDiagnostics), for: .touchUpInside)
        button.translatesAutoresizingMaskIntoConstraints = false
        return button
    }()

    private(set) lazy var exitButton: UIButton = {
        let button = UIButton(type: .system)
        var configuration: UIButton.Configuration
        if #available(iOS 26.0, *) {
            configuration = .glass()
        } else {
            configuration = .gray()
        }
        let symbolConfiguration = UIImage.SymbolConfiguration(pointSize: 19, weight: .bold)
        configuration.image = UIImage(
            systemName: "rectangle.portrait.and.arrow.right",
            withConfiguration: symbolConfiguration
        )?.withTintColor(.systemRed, renderingMode: .alwaysOriginal)
        configuration.cornerStyle = .capsule
        configuration.baseForegroundColor = .systemRed
        button.configuration = configuration
        button.tintColor = .systemRed
        button.accessibilityLabel = "Exit Game"
        button.accessibilityHint = "Stops the game and returns to your library"
        button.addTarget(self, action: #selector(exitGame), for: .touchUpInside)
        button.translatesAutoresizingMaskIntoConstraints = false
        return button
    }()

    private lazy var fpsIndicator: UIButton = {
        let indicator = UIButton(type: .system)
        var configuration: UIButton.Configuration
        if #available(iOS 26.0, *) {
            configuration = .glass()
        } else {
            configuration = .gray()
        }
        configuration.title = "— FPS"
        configuration.cornerStyle = .capsule
        configuration.baseForegroundColor = .systemYellow
        indicator.configuration = configuration
        indicator.isUserInteractionEnabled = false
        indicator.accessibilityLabel = "Presented frame rate"
        indicator.translatesAutoresizingMaskIntoConstraints = false
        return indicator
    }()

    private var fpsTimer: Timer?
    private var fpsSampleTime = ProcessInfo.processInfo.systemUptime
    private var fpsSampleFrames: UInt32 = 0

    override var supportedInterfaceOrientations: UIInterfaceOrientationMask {
        allowedOrientations
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .clear
        view.addSubview(exitButton)
        view.addSubview(diagnosticsButton)
        launchStatus.text = "Starting app…"
        launchStatus.font = .preferredFont(forTextStyle: .subheadline)
        launchStatus.textColor = .white
        launchStatus.backgroundColor = UIColor.black.withAlphaComponent(0.8)
        launchStatus.textAlignment = .center
        launchStatus.numberOfLines = 0
        launchStatus.layer.cornerRadius = 12
        launchStatus.clipsToBounds = true
        launchStatus.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(launchStatus)

        NSLayoutConstraint.activate([
            exitButton.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 10),
            exitButton.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -16),
            exitButton.widthAnchor.constraint(equalToConstant: 48),
            exitButton.heightAnchor.constraint(equalToConstant: 48),
            diagnosticsButton.topAnchor.constraint(equalTo: exitButton.topAnchor),
            diagnosticsButton.trailingAnchor.constraint(equalTo: exitButton.leadingAnchor, constant: -8),
            diagnosticsButton.widthAnchor.constraint(equalToConstant: 48),
            diagnosticsButton.heightAnchor.constraint(equalToConstant: 48),
            launchStatus.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            launchStatus.centerYAnchor.constraint(equalTo: view.centerYAnchor),
            launchStatus.widthAnchor.constraint(lessThanOrEqualTo: view.widthAnchor, multiplier: 0.85),
            launchStatus.widthAnchor.constraint(greaterThanOrEqualToConstant: 230),
            launchStatus.heightAnchor.constraint(greaterThanOrEqualToConstant: 70)
        ])

        if showFPSOverride ?? UserDefaults.standard.bool(forKey: "showFPSOverlay") {
            view.addSubview(fpsIndicator)
            NSLayoutConstraint.activate([
                fpsIndicator.centerYAnchor.constraint(equalTo: exitButton.centerYAnchor),
                fpsIndicator.trailingAnchor.constraint(equalTo: diagnosticsButton.leadingAnchor, constant: -8),
                fpsIndicator.heightAnchor.constraint(equalToConstant: 48)
            ])
        }

        updateFPS()
        fpsTimer = Timer.scheduledTimer(
            timeInterval: 0.5,
            target: self,
            selector: #selector(updateFPS),
            userInfo: nil,
            repeats: true
        )
        RunLoop.main.add(fpsTimer!, forMode: .common)
    }

    deinit {
        fpsTimer?.invalidate()
    }

    func stopUpdates() {
        fpsTimer?.invalidate()
        fpsTimer = nil
    }

    @objc private func exitGame() {
        exitButton.isEnabled = false
        onExit?()
    }

    @objc private func showDiagnostics() {
        present(UIHostingController(rootView: DiagnosticsView()), animated: true)
    }

    @objc private func updateFPS() {
        let frames = EmulatorCore.running?.presentedFrames() ?? 0
        let now = ProcessInfo.processInfo.systemUptime
        let interval = now - fpsSampleTime
        // Count completed native swaps. Guest EAGL submission and UIKit
        // composition counters can both publish rates for invisible frames.
        let completed = frames >= fpsSampleFrames ? frames - fpsSampleFrames : 0
        let fps = interval > 0 ? Double(completed) / interval : 0
        fpsSampleTime = now
        fpsSampleFrames = frames
        launchStatus.isHidden = frames > 0
        if frames > 0 && !loggedFirstFrame {
            loggedFirstFrame = true
            print("[HOST-FIRST-FRAME] presented=\(frames) elapsed=\(Date().timeIntervalSince(launchStarted))s")
        }
        if frames == 0 {
            let elapsed = Int(Date().timeIntervalSince(launchStarted))
            launchStatus.text = elapsed < 10
                ? "Starting app… \(elapsed)s"
                : "Waiting for the first frame · \(elapsed)s\nOpen Diagnostics to inspect the startup log."
        }
        fpsIndicator.configuration?.title = fps > 0 ? "\(Int(fps.rounded())) FPS" : "— FPS"
        fpsIndicator.accessibilityValue = fps > 0 ? "\(Int(fps.rounded())) frames per second" : "Unavailable"
    }
}

/// Enter the nested SDL event loop from a run-loop callback. Entering it from
/// a DispatchQueue.main block leaves that serial queue occupied for the entire
/// guest session: SDL's nested run-loop pump cannot execute later main-queue
/// work, including native framework completions and keyboard/UI updates.
@MainActor
private final class GameLaunchTimerTarget: NSObject {
    private let completion: @MainActor () -> Void

    init(completion: @escaping @MainActor () -> Void) {
        self.completion = completion
        super.init()
    }

    @objc func fire(_ timer: Timer) {
        let run = completion
        timer.invalidate()
        run()
    }
}

@objc(TouchHLENativeHost)
final class TouchHLENativeHost: NSObject {
    private static let shared = TouchHLENativeHost()
    private var window: UIWindow?
    private var gameControlsWindow: GameControlsWindow?

    @MainActor
    static var currentInterfaceOrientation: UIInterfaceOrientation {
        shared.window?.windowScene?.interfaceOrientation ?? .portrait
    }

    @MainActor
    @objc class func start() {
        shared.presentLibrary()
    }

    // Native camera UI must sit above the pass-through game controls window.
    // Presenting on SDL's key window would leave the controls above the camera.
    @MainActor
    @objc class func cameraPresentationController() -> UIViewController? {
        shared.gameControlsWindow?.rootViewController ?? shared.window?.rootViewController
    }

    @MainActor
    static func restoreHostWindow() {
        guard let window = shared.window else { return }
        window.makeKeyAndVisible()
        if #available(iOS 16.0, *) {
            window.windowScene?.requestGeometryUpdate(
                .iOS(interfaceOrientations: .portrait)
            )
        }
    }

    @MainActor
    static func hideHostWindow() {
        shared.window?.isHidden = true
    }

    @MainActor
    static func prepareGameControls(
        launchOrientation: Int,
        showFPSOverride: Bool? = nil,
        completion: @escaping @MainActor () -> Void
    ) {
        shared.presentGameControls(
            launchOrientation: launchOrientation,
            showFPSOverride: showFPSOverride,
            completion: completion
        )
    }

    @MainActor
    static func hideGameControls() {
        shared.dismissGameControls()
    }

    @MainActor
    private func presentLibrary() {
        guard let windowScene = UIApplication.shared.connectedScenes
            .compactMap({ $0 as? UIWindowScene })
            .first else {
            return
        }

        let window = UIWindow(windowScene: windowScene)
        window.rootViewController = UIHostingController(rootView: LibraryView())
        window.tintColor = .systemBlue
        window.makeKeyAndVisible()
        self.window = window
    }

    @MainActor
    private func presentGameControls(
        launchOrientation: Int,
        showFPSOverride: Bool?,
        completion: @escaping @MainActor () -> Void
    ) {
        guard gameControlsWindow == nil,
              let windowScene = window?.windowScene
        else {
            completion()
            return
        }

        let controlsWindow = GameControlsWindow(windowScene: windowScene)
        controlsWindow.windowLevel = UIWindow.Level.normal + 3
        controlsWindow.accessibilityIdentifier = "touchHLE.gameControls"
        controlsWindow.backgroundColor = .clear

        let viewController = GameControlsViewController()
        viewController.showFPSOverride = showFPSOverride
        let launchOrientationMask: UIInterfaceOrientationMask
        switch launchOrientation {
        case 1:
            launchOrientationMask = .landscapeLeft
        case 2:
            launchOrientationMask = .landscapeRight
        default:
            launchOrientationMask = .portrait
        }
        viewController.allowedOrientations = launchOrientationMask
        viewController.onExit = { [weak self] in
            self?.returnToLibrary()
        }

        controlsWindow.rootViewController = viewController
        viewController.loadViewIfNeeded()
        controlsWindow.interactiveViews = [viewController.exitButton, viewController.diagnosticsButton]
        controlsWindow.isHidden = false
        gameControlsWindow = controlsWindow

        touchHLEApplyOrientation(
            launchOrientationMask,
            viewController: viewController,
            scene: windowScene
        )
        waitForGameSurface(
            windowScene: windowScene,
            orientationMask: launchOrientationMask,
            expectsLandscape: launchOrientation == 1 || launchOrientation == 2,
            remainingAttempts: 30,
            completion: completion
        )
    }

    @MainActor
    private func waitForGameSurface(
        windowScene: UIWindowScene,
        orientationMask: UIInterfaceOrientationMask,
        expectsLandscape: Bool,
        remainingAttempts: Int,
        completion: @escaping @MainActor () -> Void
    ) {
        let bounds = windowScene.coordinateSpace.bounds
        let hasExpectedShape = expectsLandscape
            ? bounds.width > bounds.height
            : bounds.height >= bounds.width
        let hasExpectedOrientation = expectsLandscape
            ? windowScene.interfaceOrientation.isLandscape
            : windowScene.interfaceOrientation.isPortrait

        if (hasExpectedShape && hasExpectedOrientation) || remainingAttempts == 0 {
            gameControlsWindow?.frame = bounds
            gameControlsWindow?.layoutIfNeeded()
            if let viewController = gameControlsWindow?.rootViewController as? GameControlsViewController {
                viewController.allowedOrientations = orientationMask
                touchHLEApplyOrientation(
                    orientationMask,
                    viewController: viewController,
                    scene: nil
                )
            }
            print(
                "touchHLE game surface ready: orientation=\(windowScene.interfaceOrientation.rawValue) " +
                "bounds=\(Int(bounds.width))x\(Int(bounds.height))"
            )
            // `interfaceOrientation` flips as soon as the rotation is applied,
            // but UIKit's scene-geometry transaction can still be in flight.
            // The emulator takes the main thread and never gives it back, so if
            // we start it mid-transition the scene never finishes rotating and
            // UIKit stops dispatching touches to every window in it — timers
            // and hit-testing keep working, which is what made this so hard to
            // see. Give the transition run-loop turns to commit first.
            let target = GameLaunchTimerTarget(completion: completion)
            let timer = Timer(
                timeInterval: 1.0,
                target: target,
                selector: #selector(GameLaunchTimerTarget.fire(_:)),
                userInfo: nil,
                repeats: false
            )
            RunLoop.main.add(timer, forMode: .common)
            return
        }

        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { [weak self] in
            self?.waitForGameSurface(
                windowScene: windowScene,
                orientationMask: orientationMask,
                expectsLandscape: expectsLandscape,
                remainingAttempts: remainingAttempts - 1,
                completion: completion
            )
        }
    }

    @MainActor
    private func dismissGameControls() {
        (gameControlsWindow?.rootViewController as? GameControlsViewController)?.stopUpdates()
        gameControlsWindow?.isHidden = true
        gameControlsWindow?.rootViewController = nil
        gameControlsWindow = nil
    }

    @MainActor
    @objc private func returnToLibrary() {
        EmulatorCore.running?.requestExit()
    }
}

private struct LibraryView: View {
    @StateObject private var library = GameLibrary()
    @State private var showingImporter = false
    @State private var showingSettings = false
    @State private var showingAbout = false
    @State private var showingDiagnostics = false
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.openURL) private var openURL

    @AppStorage("scaleHack") private var scaleHack = 1
    @AppStorage("orientation") private var orientation = 0
    @AppStorage("networkAccess") private var networkAccess = false
    @AppStorage("analogTilt") private var analogTilt = true

    private static let ipaType = UTType(filenameExtension: "ipa") ?? .archive

    var body: some View {
        TouchHLENavigationContainer {
            ZStack {
                LibraryBackground()

                if library.games.isEmpty {
                    TouchHLEEmptyState(
                        title: "No Games Yet",
                        systemImage: "gamecontroller",
                        description: "Import a 32-bit iPhone game to add it to your library."
                    )
                } else {
                    ScrollView {
                        LazyVGrid(
                            columns: [GridItem(.adaptive(minimum: 150), spacing: 16)],
                            spacing: 16
                        ) {
                            ForEach(library.games) { game in
                                GameCard(
                                    game: game,
                                    launch: {
                                        library.launch(
                                            game,
                                            scaleHack: scaleHack,
                                            orientation: orientation,
                                            networkAccess: networkAccess,
                                            analogTilt: analogTilt
                                        )
                                    },
                                    delete: { library.delete(game) }
                                )
                            }
                        }
                        .padding(.horizontal, 18)
                        .padding(.top, 12)
                        .padding(.bottom, 110)
                    }
                    .refreshable {
                        library.reload()
                    }
                }
            }
            .navigationTitle("Library")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        showingAbout = true
                    } label: {
                        Label("About", systemImage: "info.circle")
                    }
                }

                ToolbarItemGroup(placement: .topBarTrailing) {
                    Button {
                        showingDiagnostics = true
                    } label: {
                        Label("Diagnostics", systemImage: "doc.text.magnifyingglass")
                    }
                    Button {
                        showingSettings = true
                    } label: {
                        Label("Settings", systemImage: "gearshape")
                    }
                }
            }
            .safeAreaInset(edge: .bottom) {
                Button {
                    showingImporter = true
                } label: {
                    Label("Import Game", systemImage: "plus")
                        .font(.headline)
                        .padding(.horizontal, 22)
                        .padding(.vertical, 13)
                }
                .buttonStyle(.plain)
                .touchHLEImportButtonStyle()
                .padding(.bottom, 8)
            }
            .fileImporter(
                isPresented: $showingImporter,
                allowedContentTypes: [Self.ipaType],
                allowsMultipleSelection: false
            ) { result in
                switch result {
                case .success(let urls):
                    if let url = urls.first {
                        library.importGame(from: url)
                    }
                case .failure(let error):
                    library.importError = error.localizedDescription
                }
            }
            .sheet(isPresented: $showingSettings) {
                SettingsView()
            }
            .sheet(isPresented: $showingAbout) {
                AboutView()
            }
            .sheet(isPresented: $showingDiagnostics) {
                DiagnosticsView()
            }
            .alert("Couldn’t Import Game", isPresented: errorBinding(for: $library.importError)) {
                Button("OK", role: .cancel) {}
            } message: {
                Text(library.importError ?? "Unknown error")
            }
            .alert("Game Couldn’t Start", isPresented: errorBinding(for: $library.launchError)) {
                Button("OK", role: .cancel) {}
            } message: {
                Text(library.launchError ?? "Unknown error")
            }
            .overlay {
                if library.isLaunching {
                    VStack(spacing: 12) {
                        ProgressView()
                        Text("Starting game…")
                            .font(.headline)
                    }
                    .padding(24)
                    .touchHLELaunchOverlayStyle()
                }
            }
        }
        .touchHLEOnChange(of: scenePhase) { newPhase in
            if newPhase == .active {
                library.reload()
                RemoteLogSender.shared.startIfConfigured()
            }
        }
        .task { RemoteLogSender.shared.startIfConfigured() }
    }

    private func errorBinding(for error: Binding<String?>) -> Binding<Bool> {
        Binding(
            get: { error.wrappedValue != nil },
            set: { isPresented in
                if !isPresented {
                    error.wrappedValue = nil
                }
            }
        )
    }
}

private extension View {
    @ViewBuilder
    func touchHLEImportButtonStyle() -> some View {
        if #available(iOS 26.0, *) {
            glassEffect(.regular.tint(.blue).interactive(), in: Capsule())
        } else {
            background(.ultraThinMaterial, in: Capsule())
                .overlay {
                    Capsule().stroke(.blue.opacity(0.2), lineWidth: 1)
                }
        }
    }

    @ViewBuilder
    func touchHLELaunchOverlayStyle() -> some View {
        if #available(iOS 26.0, *) {
            glassEffect(.regular, in: RoundedRectangle(cornerRadius: 24, style: .continuous))
        } else {
            background(
                .ultraThinMaterial,
                in: RoundedRectangle(cornerRadius: 24, style: .continuous)
            )
        }
    }
}

private struct LibraryBackground: View {
    var body: some View {
        ZStack {
            Color(uiColor: .systemGroupedBackground)
            LinearGradient(
                colors: [
                    Color.blue.opacity(0.13),
                    Color.clear,
                    Color.indigo.opacity(0.08)
                ],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )
        }
        .ignoresSafeArea()
    }
}

private struct GameCard: View {
    let game: GameFile
    let launch: () -> Void
    let delete: () -> Void

    /// `nil` means this game follows the default core.
    @State private var coreOverride: CoreKind?
    @State private var showingGameSettings = false
    @AppStorage("defaultCore") private var defaultCoreRaw = ""

    private var defaultCore: CoreKind {
        CoreSelection.kind(forStoredDefault: defaultCoreRaw)
    }

    private var core: CoreKind {
        coreOverride ?? defaultCore
    }

    private var coreSelection: Binding<CoreKind?> {
        Binding(
            get: { coreOverride },
            set: { newValue in
                coreOverride = newValue
                CoreSelection.setOverride(newValue, forBundleIdentifier: game.bundleIdentifier)
            }
        )
    }

    var body: some View {
        Button(action: launch) {
            VStack(alignment: .leading, spacing: 14) {
                ZStack {
                    RoundedRectangle(cornerRadius: 22, style: .continuous)
                        .fill(
                            LinearGradient(
                                colors: [.blue.opacity(0.2), .indigo.opacity(0.12)],
                                startPoint: .topLeading,
                                endPoint: .bottomTrailing
                            )
                        )

                    if let icon = game.icon {
                        Image(uiImage: icon)
                            .resizable()
                            .interpolation(.high)
                            .scaledToFit()
                            .frame(width: 82, height: 82)
                            .shadow(color: .black.opacity(0.18), radius: 8, y: 4)
                    } else {
                        Image(systemName: "gamecontroller.fill")
                            .font(.system(size: 42, weight: .medium))
                            .foregroundStyle(.blue)
                    }
                }
                .frame(height: 112)

                VStack(alignment: .leading, spacing: 3) {
                    Text(game.displayName)
                        .font(.headline)
                        .lineLimit(2)
                        .minimumScaleFactor(0.8)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(CoreKind.installed.count > 1 ? core.displayName : "Tap to play")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(12)
            .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 28, style: .continuous))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(game.displayName)
        .accessibilityHint("Starts this game in \(core.displayName)")
        .contextMenu {
            Button { showingGameSettings = true } label: {
                Label("游戏设置", systemImage: "slider.horizontal.3")
            }
            if CoreKind.installed.count > 1, game.bundleIdentifier != nil {
                Picker("Core", selection: coreSelection) {
                    Text("Default (\(defaultCore.displayName))")
                        .tag(CoreKind?.none)
                    ForEach(CoreKind.installed) { kind in
                        Text(kind.displayName).tag(CoreKind?.some(kind))
                    }
                }
            }

            Button(role: .destructive, action: delete) {
                Label("Remove from Library", systemImage: "trash")
            }
        }
        .sheet(isPresented: $showingGameSettings) {
            PerGameSettingsView(filename: game.url.lastPathComponent, displayName: game.displayName)
        }
        .onAppear {
            coreOverride = CoreSelection.override(forBundleIdentifier: game.bundleIdentifier)
        }
    }
}

private struct PerGameSettingsView: View {
    let filename: String
    let displayName: String
    @Environment(\.dismiss) private var dismiss
    @State private var profile: GameLaunchProfile
    @State private var showingResources = false
    @State private var importingResources = false
    @State private var resourceMessage: String?

    init(filename: String, displayName: String) {
        self.filename = filename
        self.displayName = displayName
        _profile = State(initialValue: GameProfileStore().load(filename))
    }

    private func booleanChoice(_ title: String, value: Binding<Bool?>) -> some View {
        Picker(title, selection: value) {
            Text("跟随全局").tag(Bool?.none)
            Text("开启").tag(Bool?.some(true))
            Text("关闭").tag(Bool?.some(false))
        }
    }

    private func importResources(_ result: Result<[URL], Error>) {
        guard case let .success(urls) = result, let source = urls.first else {
            if case let .failure(error) = result { resourceMessage = error.localizedDescription }
            return
        }
        importingResources = true
        // Resolve the dylib on the UI thread; copying/decompression stays off it.
        do {
            let core = try EmulatorCore.load(.interpreter)
            let (id, destination) = try ResourcePackStore.newDestination()
            DispatchQueue.global(qos: .userInitiated).async {
                let access = source.startAccessingSecurityScopedResource()
                defer { if access { source.stopAccessingSecurityScopedResource() } }
                var coordinationError: NSError?
                var outcome: Result<Int, Error> = .failure(NSError(domain: "ResourcePack", code: 3, userInfo: [NSLocalizedDescriptionKey: "无法读取所选资源"]))
                NSFileCoordinator().coordinate(readingItemAt: source, options: [], error: &coordinationError) { readable in
                    outcome = Result { try core.importResources(from: readable, to: destination) }
                }
                if let coordinationError { outcome = .failure(coordinationError) }
                DispatchQueue.main.async {
                    importingResources = false
                    switch outcome {
                    case let .success(count):
                        let oldID = profile.resourcePackID
                        profile.resourcePackID = id
                        profile.resourcePackName = source.lastPathComponent
                        GameProfileStore().save(profile, for: filename)
                        ResourcePackStore.remove(oldID)
                        resourceMessage = "已导入\(count)项资源，下次启动时加载。"
                    case let .failure(error): resourceMessage = error.localizedDescription
                    }
                }
            }
        } catch {
            importingResources = false
            resourceMessage = error.localizedDescription
        }
    }

    var body: some View {
        TouchHLENavigationContainer {
            Form {
                Section {
                    Text(displayName).font(.headline)
                    Text(filename).font(.caption).foregroundStyle(.secondary)
                }
                Section {
                    Picker("屏幕方向", selection: $profile.orientation) {
                        Text("跟随全局").tag(Int?.none)
                        Text("自动（按游戏声明）").tag(Int?.some(OrientationSetting.automatic))
                        Text("竖屏").tag(Int?.some(OrientationSetting.portrait))
                        Text("横屏（前摄在左）").tag(Int?.some(OrientationSetting.landscapeRight))
                        Text("横屏（前摄在右）").tag(Int?.some(OrientationSetting.landscapeLeft))
                    }
                    Picker("屏幕规格", selection: $profile.screen) {
                        Text("自动").tag(GameLaunchProfile.Screen.automatic)
                        Text("经典 320 × 480").tag(GameLaunchProfile.Screen.classic)
                        Text("Retina 320 × 480").tag(GameLaunchProfile.Screen.retina)
                        Text("宽屏 320 × 568").tag(GameLaunchProfile.Screen.widescreen)
                    }
                    Picker("渲染倍率", selection: $profile.scaleHack) {
                        Text("跟随全局").tag(Int?.none)
                        ForEach(1...4, id: \.self) { factor in
                            Text("\(factor)×").tag(Int?.some(factor))
                        }
                    }
                } header: { Text("显示") } footer: {
                    Text("横屏可指定前摄所在的一侧。屏幕规格和渲染倍率用于兼容游戏布局与分辨率。")
                }
                Section {
                    Picker("画面呈现", selection: $profile.presentation) {
                        Text("自动").tag(GameLaunchProfile.Presentation.automatic)
                        Text("兼容合成").tag(GameLaunchProfile.Presentation.composite)
                        Text("直接呈现").tag(GameLaunchProfile.Presentation.direct)
                    }
                    Picker("输出分辨率", selection: $profile.nativeResolution) {
                        Text("自动（跟随旧屏幕规格）").tag(Bool?.none)
                        Text("标准（减少呈现开销）").tag(Bool?.some(false))
                        Text("本机原生").tag(Bool?.some(true))
                    }
                    Toggle("纹理黑块兼容", isOn: $profile.textureFilterFix)
                    Toggle("尝试 OpenGL ES 2 上下文", isOn: $profile.preferGLES2)
                    Picker("帧率上限", selection: $profile.frameLimit) {
                        Text("自动").tag(GameLaunchProfile.FrameLimit.automatic)
                        Text("30 FPS").tag(GameLaunchProfile.FrameLimit.thirty)
                        Text("60 FPS").tag(GameLaunchProfile.FrameLimit.sixty)
                    }
                    booleanChoice("显示帧率", value: $profile.showFPS)
                } header: { Text("画面兼容") } footer: {
                    Text("标准输出可降低呈现开销，本机原生输出保留更高精度。兼容合成适合包含原生控件的画面。纹理选项用于未提供完整缩略层的图片，ES 2 上下文供可编程渲染尝试。")
                }
                Section {
                    booleanChoice("网络访问", value: $profile.networkAccess)
                    Picker("Game Center", selection: $profile.gameCenter) {
                        Text("默认处理").tag(GameLaunchProfile.GameCenter.automatic)
                        Text("本地离线玩家").tag(GameLaunchProfile.GameCenter.localPlayer)
                    }
                } header: { Text("服务兼容") } footer: {
                    Text("本地离线玩家提供本机玩家身份，供依赖 Game Center 初始化的游戏使用；不登录 Apple 账号，不提供在线排行榜或联机。")
                }
                Section("本地音乐") {
                    NavigationLink { ImportedMusicView() } label: { Label("导入和管理歌曲", systemImage: "music.note.list") }
                    booleanChoice("使用导入的资料库", value: $profile.importedMusic)
                    Button("使用本地音乐并关闭联网") {
                        profile.importedMusic = true
                        profile.networkAccess = false
                    }
                }
                Section {
                    booleanChoice("手柄摇杆模拟倾斜", value: $profile.analogTilt)
                    Picker("游戏语言", selection: $profile.language) {
                        Text("自动").tag(GameLaunchProfile.Language.automatic)
                        Text("简体中文").tag(GameLaunchProfile.Language.chinese)
                        Text("English").tag(GameLaunchProfile.Language.english)
                    }
                } header: { Text("输入与语言") } footer: {
                    Text("手机传感器由兼容层接入，摇杆选项只控制手柄模拟。语言取决于游戏自身提供的资源。")
                }
                Section {
                    if let manifest = SystemResourceStore.installedManifest {
                        Picker("系统资源版本", selection: Binding(
                            get: { profile.systemResourceVariantID ?? "" },
                            set: { profile.systemResourceVariantID = $0.isEmpty ? nil : $0 }
                        )) {
                            Text("跟随全局默认").tag("")
                            ForEach(manifest.variants) { variant in Text(variant.title).tag(variant.identifier) }
                        }
                    } else {
                        Text("可先在全局设置中导入共用系统资源包").font(.footnote).foregroundStyle(.secondary)
                    }
                    if let name = profile.resourcePackName { Text(name).font(.subheadline) }
                    Button(importingResources ? "正在导入…" : "导入资源 ZIP 或文件夹") { showingResources = true }
                        .disabled(importingResources)
                    if profile.resourcePackID != nil {
                        Button("移除这个应用的资源包", role: .destructive) {
                            let oldID = profile.resourcePackID
                            profile.resourcePackID = nil
                            profile.resourcePackName = nil
                            GameProfileStore().save(profile, for: filename)
                            ResourcePackStore.remove(oldID)
                        }
                    }
                    if let resourceMessage { Text(resourceMessage).font(.caption).foregroundStyle(.secondary) }
                } header: { Text("应用独占资源包") } footer: {
                    Text("选择根目录含 Library 或 System/Library 的资源包。导入后按原目录加载；应用所需的框架能力也必须由兼容层支持。")
                }
                Section {
                    Button("恢复这个游戏的默认设置", role: .destructive) {
                        let oldID = profile.resourcePackID
                        profile = GameLaunchProfile()
                        GameProfileStore().remove(filename)
                        ResourcePackStore.remove(oldID)
                    }
                } footer: {
                    Text("设置自动保存，下次启动这个游戏时生效。恢复设置不会删除游戏存档。")
                }
            }
            .disabled(importingResources)
            .navigationTitle("游戏设置")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("完成") {
                        GameProfileStore().save(profile, for: filename)
                        dismiss()
                    }
                    .disabled(importingResources)
                }
            }
        }
        .touchHLEOnChange(of: profile) { value in
            GameProfileStore().save(value, for: filename)
        }
        .fileImporter(isPresented: $showingResources, allowedContentTypes: [.zip, .folder], allowsMultipleSelection: false, onCompletion: importResources)
        .interactiveDismissDisabled(importingResources)
    }
}

private struct SettingsView: View {
    @Environment(\.dismiss) private var dismiss
    @AppStorage("scaleHack") private var scaleHack = 1
    @AppStorage("orientation") private var orientation = 0
    @AppStorage("networkAccess") private var networkAccess = false
    @AppStorage("analogTilt") private var analogTilt = true
    @AppStorage("defaultCore") private var defaultCoreRaw = ""

    private var defaultCore: CoreKind {
        CoreSelection.kind(forStoredDefault: defaultCoreRaw)
    }

    var body: some View {
        TouchHLENavigationContainer {
            Form {
                if CoreKind.installed.count > 1 {
                    Section {
                        ForEach(CoreKind.installed) { kind in
                            CoreChoiceRow(kind: kind, isSelected: kind == defaultCore) {
                                defaultCoreRaw = kind.rawValue
                            }
                        }
                    } header: {
                        Text("Emulator Core")
                    } footer: {
                        Text("Games use this core unless you pick a different one for them. Touch and hold a game in your library to do that.")
                    }
                }

                Section("Display") {
                    Picker("Resolution Scale", selection: $scaleHack) {
                        Text("Off").tag(1)
                        Text("2×").tag(2)
                        Text("3×").tag(3)
                        Text("4×").tag(4)
                    }

                    Picker("Starting Orientation", selection: $orientation) {
                        Text("Automatic").tag(OrientationSetting.automatic)
                        Text("Portrait").tag(OrientationSetting.portrait)
                        Text("Landscape Left").tag(OrientationSetting.landscapeLeft)
                        Text("Landscape Right").tag(OrientationSetting.landscapeRight)
                    }
                }

                Section {
                    Toggle("Network Access", isOn: $networkAccess)
                } header: {
                    Text("Permissions")
                } footer: {
                    Text("Some games need network access. Leave this off unless a game requires it.")
                }

                Section("Controls") {
                    Toggle("Analog Sticks Control Tilt", isOn: $analogTilt)
                }

                Section("系统资源") {
                    NavigationLink {
                        SystemResourceSettingsView()
                    } label: {
                        Label("系统资源包", systemImage: "archivebox")
                    }
                }

                Section("本地音乐") {
                    NavigationLink { ImportedMusicView() } label: { Label("本地音乐", systemImage: "music.note.list") }
                }

                Section("Advanced") {
                    NavigationLink {
                        DeveloperToolsView()
                    } label: {
                        Label("Developer Tools", systemImage: "wrench.and.screwdriver")
                    }
                }

                Section {
                    Text("Settings apply the next time you start a game.")
                        .foregroundStyle(.secondary)
                }
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") {
                        dismiss()
                    }
                }
            }
        }
    }
}

/// One core in the settings list: name, version, what it is for, and a
/// checkmark. A list of these reads more clearly than a picker, and it leaves
/// room to say what each core actually does.
private struct CoreChoiceRow: View {
    let kind: CoreKind
    let isSelected: Bool
    let select: () -> Void

    var body: some View {
        Button(action: select) {
            HStack(alignment: .top, spacing: 12) {
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 7) {
                        Text(kind.displayName)
                            .font(.body.weight(isSelected ? .semibold : .regular))
                            .foregroundStyle(.primary)
                        Text(kind.version)
                            .font(.caption2.weight(.medium))
                            .foregroundStyle(.secondary)
                            .padding(.horizontal, 7)
                            .padding(.vertical, 2)
                            .background(.quaternary, in: Capsule())
                    }
                    Text(kind.summary)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }

                Spacer(minLength: 0)

                Image(systemName: "checkmark")
                    .font(.body.weight(.semibold))
                    .foregroundStyle(Color.accentColor)
                    .opacity(isSelected ? 1 : 0)
                    .accessibilityHidden(true)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(isSelected ? [.isButton, .isSelected] : .isButton)
    }
}

private struct DeveloperToolsView: View {
    @AppStorage("showFPSOverlay") private var showFPSOverlay = false

    var body: some View {
        Form {
            Section {
                Toggle("Show FPS During Games", isOn: $showFPSOverlay)
            } header: {
                Text("Performance")
            } footer: {
                Text("Displays a small frame-rate counter beside the exit button. This is intended for testing and is off by default.")
            }
        }
        .navigationTitle("Developer Tools")
        .navigationBarTitleDisplayMode(.inline)
    }
}

private struct AboutView: View {
    @Environment(\.dismiss) private var dismiss

    /// The asset catalog copy, not the app icon. `CFBundleIconFiles` only
    /// reaches `AppIcon60x60`, whose largest bundled representation is 120x120,
    /// and this is drawn at 88pt — 264 pixels on a 3x screen, so the icon
    /// arrived visibly upscaled. Falls back to the old lookup if the asset is
    /// ever missing.
    private var appIcon: UIImage? {
        if let icon = UIImage(named: "AboutIcon") {
            return icon
        }

        guard
            let icons = Bundle.main.infoDictionary?["CFBundleIcons"] as? [String: Any],
            let primaryIcon = icons["CFBundlePrimaryIcon"] as? [String: Any],
            let iconFiles = primaryIcon["CFBundleIconFiles"] as? [String],
            let iconName = iconFiles.last
        else {
            return nil
        }

        return UIImage(named: iconName)
    }

    var body: some View {
        TouchHLENavigationContainer {
            List {
                Section {
                    VStack(spacing: 14) {
                        Group {
                            if let appIcon {
                                Image(uiImage: appIcon)
                                    .resizable()
                                    .scaledToFill()
                            } else {
                                Image(systemName: "iphone.gen3")
                                    .font(.system(size: 42, weight: .medium))
                                    .foregroundStyle(.blue)
                            }
                        }
                        .frame(width: 88, height: 88)
                        .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))

                        VStack(spacing: 4) {
                            Text("OldNewiOS")
                                .font(.title2.bold())
                            Text("A playful emulator for iOS")
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                        }

                        Text(
                            CoreKind.installed
                                .map { "\($0.displayName) \($0.version)" }
                                .joined(separator: " • ")
                        )
                        .font(.footnote)
                        .foregroundStyle(.tertiary)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 18)
                }

                Section("About") {
                    Text("OldNewiOS plays older 32-bit iPhone games on modern devices, without including any Apple software. It is an experimental community project, and no games are included.")

                    Link(destination: URL(string: "https://github.com/fengluoxiao/theoldnewiOS")!) {
                        Label("OldNewiOS on GitHub", systemImage: "chevron.left.forwardslash.chevron.right")
                    }
                }

                Section {
                    Text("Built on touchHLE, HyperHLE, Applesauce and the ARM interpreter from moleworld-dev, with a pure ARM32 interpreter replacing the dynamic recompiler in this project.")

                    Text("OldNewiOS is an unaffiliated fork. Neither project is connected to it or endorses it, and problems you hit here should be reported to OldNewiOS rather than to them.")

                    Link(destination: URL(string: "https://touchhle.org/")!) {
                        Label("touchHLE Website", systemImage: "safari")
                    }

                    Link(destination: URL(string: "https://github.com/touchHLE/touchHLE")!) {
                        Label("touchHLE Upstream", systemImage: "chevron.left.forwardslash.chevron.right")
                    }

                    Link(destination: URL(string: "https://github.com/HyperHLE/HyperHLE")!) {
                        Label("HyperHLE Core", systemImage: "chevron.left.forwardslash.chevron.right")
                    }

                    Link(destination: URL(string: "https://appdb.touchhle.org/")!) {
                        Label("Game Compatibility", systemImage: "checkmark.seal")
                    }
                } header: {
                    Text("Credits")
                } footer: {
                    Text("Licensed under MPL-2.0, subject to the existing third-party licence requirements.")
                }
            }
            .navigationTitle("About")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") {
                        dismiss()
                    }
                }
            }
        }
    }
}

@MainActor
private struct DiagnosticsView: View {
    @Environment(\.dismiss) private var dismiss
    @State private var report = "Reading logs…"
    @State private var shareURL: URL?
    @State private var showingShare = false

    var body: some View {
        TouchHLENavigationContainer {
            ScrollView {
                RemoteLogSettings()
                Text(report)
                    .font(.system(.caption, design: .monospaced))
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding()
            }
            .navigationTitle("Diagnostics")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done") { dismiss() }
                }
                ToolbarItemGroup(placement: .primaryAction) {
                    Button { reload() } label: {
                        Label("Refresh", systemImage: "arrow.clockwise")
                    }
                    Button {
                        if shareURL != nil { showingShare = true }
                    } label: {
                        Label("Share", systemImage: "square.and.arrow.up")
                    }
                    .disabled(shareURL == nil)
                }
            }
            .task { reload() }
            .sheet(isPresented: $showingShare) {
                if let shareURL { DiagnosticShareSheet(url: shareURL) }
            }
        }
    }

    private func reload() {
        let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        report = DiagnosticReport.render(header: DiagnosticReport.header(), documents: documents)
        do {
            let folder = documents.appendingPathComponent("Diagnostics", isDirectory: true)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let url = folder.appendingPathComponent("OldNewiOS-diagnostics.txt")
            try report.write(to: url, atomically: true, encoding: .utf8)
            shareURL = url
        } catch {
            shareURL = nil
            report += "\nCould not export report: \(error.localizedDescription)"
        }
    }


}

@MainActor
private struct DiagnosticShareSheet: UIViewControllerRepresentable {
    let url: URL
    func makeUIViewController(context: Context) -> UIActivityViewController {
        let controller = UIActivityViewController(activityItems: [url], applicationActivities: nil)
        if let popover = controller.popoverPresentationController {
            popover.sourceView = controller.view
            popover.sourceRect = CGRect(x: 1, y: 1, width: 1, height: 1)
            popover.permittedArrowDirections = []
        }
        return controller
    }
    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
