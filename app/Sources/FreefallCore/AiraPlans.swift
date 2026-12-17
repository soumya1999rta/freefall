import Foundation

/// AIRA: AIRA Mini's models are the owner's own paid plans, the ones AIRA Workspace already signed in (its Claude and
/// Codex accounts) plus the Gemini CLI's sign-in. The brain's `aira:` provider (src/freefall/providers/aira_plans.py)
/// picks among them and moves to the next one when a plan is used up, so no API key is needed.
public enum AiraPlans {
    public static let providerName = "AIRA plans"
    /// What the disclosure names: the screen goes to whichever of his plans answers.
    public static let recipients = "Anthropic, OpenAI or Google (your own plans)"
    /// Only the branded app (aira/brand.py sets this bundle id) changes upstream's choices; upstream's tests and an
    /// unbranded build keep upstream's behaviour.
    public static var isAiraMini: Bool { Bundle.main.bundleIdentifier == "app.aira.mini" }

    /// True when AIRA Workspace has Claude or Codex accounts, or the Gemini CLI has been set up on this Mac.
    public static func available(home: URL = FileManager.default.homeDirectoryForCurrentUser) -> Bool {
        let fm = FileManager.default
        let workspace = home.appendingPathComponent("Library/Application Support/AIRA/workspace")
        return fm.fileExists(atPath: workspace.appendingPathComponent("claude-profiles").path)
            || fm.fileExists(atPath: workspace.appendingPathComponent("codex-accounts").path)
            || fm.fileExists(atPath: home.appendingPathComponent(".gemini").path)
    }

    /// The first model: his plans when there are any, else upstream's pick.
    public static func firstWorking(_ upstream: (provider: String, model: String),
                                    available: Bool = AiraPlans.isAiraMini && AiraPlans.available())
        -> (provider: String, model: String) {
        available ? (providerName, "default") : upstream
    }
}
