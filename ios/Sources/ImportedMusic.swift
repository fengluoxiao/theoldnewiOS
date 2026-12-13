import AVFoundation
import CryptoKit
import SwiftUI
import UniformTypeIdentifiers
import UIKit

struct ImportedTrack: Codable, Identifiable, Sendable {
    var persistentID: UInt64
    var title: String
    var artist: String
    var albumTitle: String
    var playbackDuration: Double
    var file: String
    var digest: String
    var artworkFile: String?
    var id: UInt64 { persistentID }
}

struct ImportedMusicCatalog: Codable, Sendable {
    var version = 1
    var modified = Date()
    var tracks: [ImportedTrack] = []
}

enum ImportedMusicFiles {
    static var root: URL {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("ImportedMusic", isDirectory: true)
    }
    static func read() -> ImportedMusicCatalog {
        guard let data = try? Data(contentsOf: root.appendingPathComponent("catalog.plist")),
              let catalog = try? PropertyListDecoder().decode(ImportedMusicCatalog.self, from: data),
              catalog.version == 1 else { return ImportedMusicCatalog() }
        return catalog
    }
    static func save(_ catalog: ImportedMusicCatalog) throws {
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let encoder = PropertyListEncoder()
        encoder.outputFormat = .binary
        try encoder.encode(catalog).write(to: root.appendingPathComponent("catalog.plist"), options: .atomic)
    }
    static func importTrack(_ source: URL) async throws -> ImportedTrack {
        let fm = FileManager.default
        let folder = root.appendingPathComponent("Tracks", isDirectory: true)
        try fm.createDirectory(at: folder, withIntermediateDirectories: true)
        let ext = source.pathExtension.lowercased()
        let suffix = ext.isEmpty || ext.count > 16 ? "audio" : ext
        let temporary = folder.appendingPathComponent(".incoming-\(UUID().uuidString).\(suffix)")
        defer { try? fm.removeItem(at: temporary) }
        let access = source.startAccessingSecurityScopedResource()
        var coordinationError: NSError?
        var copyError: Error?
        NSFileCoordinator().coordinate(readingItemAt: source, options: [], error: &coordinationError) { readable in
            do { try fm.copyItem(at: readable.resolvingSymlinksInPath(), to: temporary) } catch { copyError = error }
        }
        if access { source.stopAccessingSecurityScopedResource() }
        if let error = coordinationError ?? (copyError as NSError?) { throw error }

        let asset = AVURLAsset(url: temporary)
        let playable = try await asset.load(.isPlayable)
        let protected = try await asset.load(.hasProtectedContent)
        guard playable, !protected else {
            throw NSError(domain: "ImportedMusic", code: 1, userInfo: [NSLocalizedDescriptionKey: "无法播放这个音频文件"])
        }
        let duration = try await asset.load(.duration).seconds
        guard duration.isFinite, duration > 0 else {
            throw NSError(domain: "ImportedMusic", code: 2, userInfo: [NSLocalizedDescriptionKey: "无法读取音频时长"])
        }
        let metadata = try await asset.load(.commonMetadata)
        func label(_ identifier: AVMetadataIdentifier) async -> String {
            guard let item = AVMetadataItem.metadataItems(from: metadata, filteredByIdentifier: identifier).first else { return "" }
            return (try? await item.load(.stringValue)) ?? ""
        }
        let handle = try FileHandle(forReadingFrom: temporary)
        defer { try? handle.close() }
        var hash = SHA256()
        while let bytes = try handle.read(upToCount: 1_048_576), !bytes.isEmpty { hash.update(data: bytes) }
        let digest = Array(hash.finalize())
        let identifier = digest.prefix(8).reduce(UInt64(0)) { ($0 << 8) | UInt64($1) } & 0x3fff_ffff_ffff_ffff | 0x4000_0000_0000_0000
        let hex = digest.map { String(format: "%02x", $0) }.joined()
        let name = "\(hex).\(suffix)"
        let destination = folder.appendingPathComponent(name)
        var artwork: String?
        if let item = AVMetadataItem.metadataItems(from: metadata, filteredByIdentifier: .commonIdentifierArtwork).first,
           let data = try? await item.load(.dataValue), UIImage(data: data) != nil {
            artwork = "\(hex).artwork"
            try data.write(to: folder.appendingPathComponent(artwork!), options: .atomic)
        }
        let title = await label(.commonIdentifierTitle)
        let artist = await label(.commonIdentifierArtist)
        let album = await label(.commonIdentifierAlbumName)
        if !fm.fileExists(atPath: destination.path) { try fm.moveItem(at: temporary, to: destination) }
        return ImportedTrack(persistentID: identifier,
                             title: title.isEmpty ? source.deletingPathExtension().lastPathComponent : title,
                             artist: artist, albumTitle: album, playbackDuration: duration,
                             file: name, digest: hex, artworkFile: artwork)
    }
}

@MainActor
final class ImportedMusicStore: NSObject, ObservableObject, AVAudioPlayerDelegate {
    @Published var catalog = ImportedMusicFiles.read()
    @Published var importing = false
    @Published var message: String?
    @Published var previewID: UInt64?
    private var preview: AVAudioPlayer?
    private var previewTrackID: UInt64?

    func preview(_ track: ImportedTrack) {
        if previewTrackID == track.persistentID, let player = preview {
            if player.isPlaying { player.pause(); previewID = nil }
            else { previewID = player.play() ? track.persistentID : nil }
            return
        }
        do {
            try AVAudioSession.sharedInstance().setCategory(.playback)
            try AVAudioSession.sharedInstance().setActive(true)
            let url = ImportedMusicFiles.root.appendingPathComponent("Tracks").appendingPathComponent(track.file)
            let player = try AVAudioPlayer(contentsOf: url)
            player.delegate = self
            guard player.play() else { throw NSError(domain: "ImportedMusic", code: 3, userInfo: [NSLocalizedDescriptionKey:"无法播放这首歌曲"]) }
            preview = player
            previewTrackID = track.persistentID
            previewID = track.persistentID
        } catch { message = error.localizedDescription }
    }
    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        Task { @MainActor [weak self] in self?.previewID = nil }
    }
    func stopPreview() { preview?.stop(); preview = nil; previewID = nil; previewTrackID = nil }

    func importFiles(_ urls: [URL]) {
        importing = true
        let existing = catalog
        Task {
            let result = await Task.detached(priority: .userInitiated) {
                var next = existing
                var failures: [String] = []
                var count = 0
                for url in urls {
                    do {
                        let track = try await ImportedMusicFiles.importTrack(url)
                        if !next.tracks.contains(where: { $0.digest == track.digest }) {
                            next.tracks.append(track)
                            count += 1
                        }
                    } catch { failures.append("\(url.lastPathComponent): \(error.localizedDescription)") }
                }
                next.modified = Date()
                do { try ImportedMusicFiles.save(next) } catch { return (existing, 0, [error.localizedDescription]) }
                return (next, count, failures)
            }.value
            catalog = result.0
            importing = false
            if !catalog.tracks.isEmpty { UserDefaults.standard.set(true, forKey: "useImportedMusic") }
            message = "已导入 \(result.1) 首歌曲" + (result.2.isEmpty ? "" : "\n" + result.2.joined(separator: "\n"))
        }
    }
    func remove(_ offsets: IndexSet) {
        stopPreview()
        var next = catalog
        let removed = offsets.map { next.tracks[$0] }
        next.tracks.remove(atOffsets: offsets)
        next.modified = Date()
        do {
            try ImportedMusicFiles.save(next)
            catalog = next
            for track in removed {
                for name in [track.file, track.artworkFile].compactMap({ $0 }) where name == (name as NSString).lastPathComponent {
                    try? FileManager.default.removeItem(at: ImportedMusicFiles.root.appendingPathComponent("Tracks").appendingPathComponent(name))
                }
            }
        } catch { message = error.localizedDescription }
    }
}

struct ImportedMusicView: View {
    @StateObject private var store = ImportedMusicStore()
    @State private var showingImporter = false
    @AppStorage("useImportedMusic") private var useImported = false

    var body: some View {
        List {
            Section {
                Toggle("使用导入的资料库", isOn: $useImported)
                Button { showingImporter = true } label: { Label("导入歌曲", systemImage: "square.and.arrow.down") }
                    .disabled(store.importing)
                if store.importing { ProgressView() }
            } footer: {
                Text("所有应用共用这份资料库。导入后重新打开音乐应用即可刷新。")
            }
            Section("\(store.catalog.tracks.count) 首歌曲") {
                ForEach(store.catalog.tracks) { track in
                    HStack {
                        Image(systemName: "music.note").foregroundStyle(.secondary)
                        VStack(alignment: .leading) {
                            Text(track.title).lineLimit(2)
                            if !track.artist.isEmpty { Text(track.artist).font(.caption).foregroundStyle(.secondary) }
                        }
                        Spacer()
                        Text(String(format: "%d:%02d", Int(track.playbackDuration) / 60, Int(track.playbackDuration) % 60))
                            .monospacedDigit().font(.caption).foregroundStyle(.secondary)
                        Button { store.preview(track) } label: {
                            Image(systemName: store.previewID == track.persistentID ? "pause.fill" : "play.fill")
                        }
                        .buttonStyle(.borderless)
                        .accessibilityLabel(store.previewID == track.persistentID ? "暂停" : "试听")
                    }
                }
                .onDelete(perform: store.remove)
            }
        }
        .navigationTitle("本地音乐")
        .onDisappear { store.stopPreview() }
        .disabled(store.importing)
        .fileImporter(isPresented: $showingImporter, allowedContentTypes: [.audio], allowsMultipleSelection: true) { result in
            switch result {
            case .success(let urls): store.importFiles(urls)
            case .failure(let error): store.message = error.localizedDescription
            }
        }
        .alert("本地音乐", isPresented: Binding(get: { store.message != nil }, set: { if !$0 { store.message = nil } })) {
            Button("好") { store.message = nil }
        } message: { Text(store.message ?? "") }
    }
}
