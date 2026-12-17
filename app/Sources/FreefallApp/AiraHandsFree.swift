import Foundation
import FreefallClient
import FreefallCore
import SwiftUI

/// AIRA: the switch for hands-free "AIRA, …" (src/freefall/aira_handsfree.py). It lives in
/// ~/.config/aira-mini/mini.json, which the brain reads when a session starts, so turning it on or off restarts
/// the brain the app started.
enum AiraMiniSettings {
    static var file: URL {
        FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".config/aira-mini/mini.json")
    }

    static func read(at url: URL = file) -> [String: Any] {
        guard let data = try? Data(contentsOf: url),
              let d = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return [:] }
        return d
    }

    static func handsFree(at url: URL = file) -> Bool { read(at: url)["hands_free"] as? Bool ?? false }

    static func setHandsFree(_ on: Bool, at url: URL = file) {
        var d = read(at: url)
        d["hands_free"] = on
        try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        if let data = try? JSONSerialization.data(withJSONObject: d, options: [.prettyPrinted, .sortedKeys]) {
            try? data.write(to: url, options: .atomic)
        }
    }
}

struct AiraHandsFreeSection: View {
    @ObservedObject var state: AppState
    @ViewState private var on = AiraMiniSettings.handsFree()

    var body: some View {
        Section(header: FormHeader("Hands-free")) {
            Toggle(isOn: Binding(get: { on }, set: { value in
                on = value
                AiraMiniSettings.setHandsFree(value)
                state.brainSettingsChanged()
            })) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Listen for \u{201C}AIRA, \u{2026}\u{201D}")
                    Text("Say \u{201C}AIRA, open Notes\u{201D} without pressing anything. Only the speech model on this Mac hears the room, and only what starts with her name runs; everything else is dropped at once. It pauses while you hold the talk keys and while AIRA on this Mac is listening.")
                        .font(T.callout).foregroundStyle(P.ink2)
                    if on && LocalSpeechModel.named(state.speechModel) == nil {
                        Text("Hands-free needs a speech model downloaded in Speech recognition above; it never uses a cloud service.")
                            .font(T.callout).foregroundStyle(P.hold)
                    }
                }
            }
        }
    }
}
