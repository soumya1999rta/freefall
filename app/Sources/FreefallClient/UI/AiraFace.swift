import AppKit
import SwiftUI

/// AIRA: her face inside the companion's circle. AIRA Mini's build (aira/build.sh) cuts aira-face.png from the
/// Sitting Aira portrait into the app's Resources; without that picture (tests, the CLI) the companion stays the drop.
/// The face shows while she is ready, listening, thinking or working; the pause, "!" and check glyphs keep their place.
struct AiraFace: View {
    let state: BuddyState
    static let image: NSImage? = Bundle.main.url(forResource: "aira-face", withExtension: "png")
        .flatMap { NSImage(contentsOf: $0) }

    var body: some View {
        if let image = Self.image, state.usesCanopy, state != .done {
            Image(nsImage: image)
                .resizable()
                .interpolation(.high)
                .aspectRatio(contentMode: .fill)
                .frame(width: 15, height: 15)
                .clipShape(Circle())
                .overlay(Circle().stroke(.white.opacity(0.85), lineWidth: 0.7))
                .position(x: 16, y: 16)
                .transition(.opacity)
        }
    }
}
