import Foundation
import Network
import SwiftUI
import UIKit

enum DiagnosticReport {
    @MainActor static func header() -> String {
        let lastApp = UserDefaults.standard.string(forKey: "lastLaunchedApp") ?? "(none)"
        let frames = EmulatorCore.running?.presentedFrames() ?? EmulatorCore.lastPresentedFrames
        let frameDescription = frames.map { String($0) } ?? "unavailable in this host session"
        var lines = ["OldNewiOS diagnostic report",
            "Time: \(ISO8601DateFormatter().string(from: Date()))",
            "Device: \(UIDevice.current.model) / \(UIDevice.current.systemName) \(UIDevice.current.systemVersion)",
            "Last app: \(lastApp)",
            "Core running: \(EmulatorCore.running != nil)",
            "Presented frames: \(frameDescription)",
            "Log attribution: retained sections may contain earlier applications; identify each by its App bundle info / HOST-LAUNCH markers."]
        let mediaRoot = getenv("OLDNEWIOS_IMPORTED_MUSIC_ROOT").map { String(cString: $0) }
        lines.append("Imported media: enabled=\(UserDefaults.standard.bool(forKey: "useImportedMusic")); active=\(mediaRoot != nil)")
        if let url = Bundle.main.url(forResource: "oldnewios-build", withExtension: "json"),
           let receipt = try? String(contentsOf: url, encoding: .utf8) {
            lines.append("\nBUILD\n\(receipt)")
        }
        for key in ["OLDNEWIOS_RESOURCE_ROOT", "OLDNEWIOS_SYSTEM_RESOURCE_ROOT"] {
            guard let value = getenv(key) else { lines.append("\(key): none"); continue }
            let root = URL(fileURLWithPath: String(cString: value))
            let manifest = root.appendingPathComponent("System/Library/dyld/OldNewiOSFrameworks.plist")
            let data = try? Data(contentsOf: manifest)
            let record = data.flatMap { try? PropertyListSerialization.propertyList(from: $0, format: nil) as? [String: Any] }
            let images = record?["Images"] as? [String] ?? []
            lines.append("\(key): framework manifest=\(data != nil); images=\(images.map { URL(fileURLWithPath: $0).lastPathComponent }.joined(separator: ","))")
        }
        return lines.joined(separator: "\n")
    }

    static func render(header: String, documents: URL) -> String {
        var parts = [header]
        let imported = ImportedMusicFiles.read()
        let catalogExists = FileManager.default.fileExists(atPath: ImportedMusicFiles.root.appendingPathComponent("catalog.plist").path)
        let available = imported.tracks.filter {
            $0.file == ($0.file as NSString).lastPathComponent &&
            FileManager.default.fileExists(atPath: ImportedMusicFiles.root.appendingPathComponent("Tracks").appendingPathComponent($0.file).path)
        }.count
        parts.append("Imported catalog: present=\(catalogExists); tracks=\(imported.tracks.count); files=\(available)")
        for name in ["touchHLE_log.txt", "touchhle-host.log", "touchhle-host-previous.log"] {
            let url = documents.appendingPathComponent(name)
            if name != "touchHLE_log.txt" {
                parts.append("\n===== \(name) (launch and UI markers) =====\n" + markers(url))
            }
            if name != "touchhle-host-previous.log" {
                parts.append("\n===== \(name) (first 16 KiB: launch provenance) =====\n" + head(url))
            }
            parts.append("\n===== \(name) (last 64 KiB) =====\n" + tail(url))
        }
        return parts.joined(separator: "\n")
    }

    // A burst of graphics-driver messages can displace the whole launch from
    // the 64 KiB tail. Keep just the bounded, non-content markers separately.
    private static func markers(_ url: URL) -> String {
        guard let handle = try? FileHandle(forReadingFrom: url) else { return "" }
        defer { try? handle.close() }
        let tags = ["[HOST-CONTROL]", "[HOST-TRANSITION]", "[LAYOUT-FITTING]", "[LAYER-EFFECT]", "[ARTWORK-REQUEST]", "[MEDIA-CONTROL]", "[STORE-BAG]", "[UPDATABLE-ASSETS]", "[UI-SUMMARY]", "[UI-GEOMETRY]", "[LAYER-MASK]", "[TABLE-UPDATE]", "[COLLECTION-UPDATE]",
                    "[JAVASCRIPT-EXCEPTION]", "[JAVASCRIPT-BRIDGE]", "[CALLBACK-ERROR]", "[UNRECOGNIZED-CALL]",
                    "ITML <Error>:", "Guest abort_report_np:", "Guest execution stopped at ", "entering emulator:"]
        var lines = [Substring]()
        var bytes = 0
        func collect(_ data: Data) {
            for line in String(decoding: data, as: UTF8.self).split(separator: "\n") {
                guard line.utf8.count <= 1024, tags.contains(where: { line.contains($0) }),
                      (line.contains("[UI-GEOMETRY]") || !lines.contains(line)) else { continue }
                lines.append(line)
                bytes += line.utf8.count + 1
            }
        }
        do {
            let length = try handle.seekToEnd()
            let chunk = 512 * 1024
            try handle.seek(toOffset: 0)
            collect(try handle.read(upToCount: chunk) ?? Data())
            if length > UInt64(chunk) {
                try handle.seek(toOffset: max(UInt64(chunk), length - UInt64(chunk)))
                collect(try handle.read(upToCount: chunk) ?? Data())
            }
        } catch { return "" }
        if bytes <= 32768 { return lines.joined(separator: "\n") }
        var first = [Substring]()
        var last = [Substring]()
        var firstBytes = 0
        var lastBytes = 0
        for line in lines {
            guard firstBytes + line.utf8.count + 1 <= 8192 else { break }
            first.append(line); firstBytes += line.utf8.count + 1
        }
        for line in lines.reversed() {
            guard lastBytes + line.utf8.count + 1 <= 32704 - firstBytes else { break }
            last.append(line); lastBytes += line.utf8.count + 1
        }
        return first.joined(separator: "\n") + "\n(middle markers omitted)\n" + last.reversed().joined(separator: "\n")
    }

    private static func head(_ url: URL) -> String {
        do {
            let handle = try FileHandle(forReadingFrom: url)
            defer { try? handle.close() }
            return String(decoding: try handle.read(upToCount: 16384) ?? Data(), as: UTF8.self)
        } catch { return "(unavailable: \(error.localizedDescription))" }
    }

    private static func tail(_ url: URL) -> String {
        do {
            let handle = try FileHandle(forReadingFrom: url)
            defer { try? handle.close() }
            let length = try handle.seekToEnd()
            try handle.seek(toOffset: length > 65536 ? length - 65536 : 0)
            return String(decoding: try handle.readToEnd() ?? Data(), as: UTF8.self)
        } catch { return "(unavailable: \(error.localizedDescription))" }
    }
}

/// The phone initiates the connection, so no inbound iOS VPN listener is needed.
/// Only host diagnostics are sent; this does not change guest networking options.
@MainActor
final class RemoteLogSender: ObservableObject {
    static let shared = RemoteLogSender()
    @Published private(set) var address = UserDefaults.standard.string(forKey: "remoteLogComputerIP") ?? ""
    @Published private(set) var status = "未连接电脑"
    private let queue = DispatchQueue(label: "OldNewiOS.RemoteLogs", qos: .utility)
    private var timer: Timer?
    private var flightID: UUID?
    private var connection: NWConnection?

    func connect(_ enteredAddress: String) {
        let ip = enteredAddress.trimmingCharacters(in: .whitespacesAndNewlines)
        guard IPv4Address(ip) != nil || IPv6Address(ip) != nil else {
            status = "请输入电脑的 Tailscale IP"; return
        }
        stop()
        address = ip
        UserDefaults.standard.set(ip, forKey: "remoteLogComputerIP")
        startIfConfigured()
    }

    func startIfConfigured() {
        guard !address.isEmpty, timer == nil else { return }
        let timer = Timer(timeInterval: 3, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.send() }
        }
        self.timer = timer
        RunLoop.main.add(timer, forMode: .common)
        send()
    }

    func stop() {
        timer?.invalidate(); timer = nil
        flightID = nil
        connection?.cancel(); connection = nil
        status = "已停止发送"
    }

    func disconnect() {
        stop(); address = ""
        UserDefaults.standard.removeObject(forKey: "remoteLogComputerIP")
    }

    private func send() {
        guard flightID == nil, !address.isEmpty else { return }
        let id = UUID(); flightID = id
        let ip = address
        let header = DiagnosticReport.header()
        let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        Task {
            // Read bounded log tails off the rendering/main thread.
            let body = await Task.detached(priority: .utility) {
                Data(DiagnosticReport.render(header: header, documents: documents).utf8)
            }.value
            guard flightID == id else { return }
            let link = NWConnection(host: NWEndpoint.Host(ip), port: 27891, using: .tcp)
            connection = link
            let host = ip.contains(":") ? "[\(ip)]" : ip
            var request = Data("POST /logs HTTP/1.1\r\nHost: \(host):27891\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: \(body.count)\r\nConnection: close\r\n\r\n".utf8)
            request.append(body)
            link.stateUpdateHandler = { [weak self] state in
                if case .failed(let error) = state {
                    Task { @MainActor in self?.finish(id, "连接失败：\(error.localizedDescription)") }
                }
            }
            link.start(queue: queue)
            link.send(content: request, completion: .contentProcessed { [weak self] error in
                Task { @MainActor in
                    if let error { self?.finish(id, "发送失败：\(error.localizedDescription)") }
                    else { self?.receive(link, id: id, accumulated: Data()) }
                }
            })
            queue.asyncAfter(deadline: .now() + 6) { [weak self] in
                Task { @MainActor in self?.finish(id, "等待电脑接收端；请确认 IP 和 Tailscale 已连接") }
            }
        }
    }

    private func receive(_ link: NWConnection, id: UUID, accumulated: Data) {
        link.receive(minimumIncompleteLength: 1, maximumLength: 512) { [weak self] data, _, complete, error in
            Task { @MainActor in
                guard let self, self.flightID == id else { return }
                var bytes = accumulated
                if let data { bytes.append(data) }
                let text = String(decoding: bytes, as: UTF8.self)
                if let line = text.components(separatedBy: "\r\n").first, text.contains("\r\n") {
                    let accepted = line.hasPrefix("HTTP/1.") && line.split(separator: " ").dropFirst().first == "200"
                    self.finish(id, accepted ? "已发送至 \(self.address) · \(Date().formatted(date: .omitted, time: .standard))" : "电脑拒绝接收：\(line)")
                } else if complete || error != nil || bytes.count >= 1024 {
                    self.finish(id, "电脑未确认接收日志")
                } else { self.receive(link, id: id, accumulated: bytes) }
            }
        }
    }

    private func finish(_ id: UUID, _ message: String) {
        guard flightID == id else { return }
        flightID = nil
        connection?.cancel(); connection = nil
        status = message
    }
}

struct RemoteLogSettings: View {
    @ObservedObject private var sender = RemoteLogSender.shared
    @State private var enteredIP = UserDefaults.standard.string(forKey: "remoteLogComputerIP") ?? ""
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("电脑实时日志").font(.headline)
            HStack {
                TextField("电脑的 Tailscale IP", text: $enteredIP)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .textFieldStyle(.roundedBorder)
                    .onSubmit { sender.connect(enteredIP) }
                Button("连接") { sender.connect(enteredIP) }
                if !sender.address.isEmpty { Button("停止") { sender.disconnect() } }
            }
            Text(sender.status).font(.caption).foregroundStyle(.secondary)
        }.padding()
    }
}
