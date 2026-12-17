import Foundation
import Testing
@testable import FreefallCore

/// AIRA: AIRA Mini starts on his own plans when AIRA Workspace has them, and says where the screen goes.
@Suite struct AiraPlansTests {
    @Test func hisPlansComeFirstWhenThereAreAny() {
        let upstream = (provider: "Demo", model: "demo")
        #expect(AiraPlans.firstWorking(upstream, available: true) == (AiraPlans.providerName, "default"))
        #expect(AiraPlans.firstWorking(upstream, available: false) == upstream)
    }

    @Test func thePlansAreAProviderThatNeedsNoKey() {
        let p = BrainLaunch.provider(named: AiraPlans.providerName)
        #expect(p.vendor == "aira")
        #expect(p.keyAccount == nil)
        #expect(!ModelChoice.needsRealModel(provider: AiraPlans.providerName, keySaved: { _ in false }))
        #expect(BrainLaunch.spec(provider: AiraPlans.providerName, model: "") == "aira:default")
    }

    @Test func theDisclosureNamesEveryCompanyOfHisPlans() {
        #expect(Disclosure.company(vendor: "aira") == AiraPlans.recipients)
        #expect(Disclosure.company(vendor: "claude-plan") == "Anthropic")
        #expect(Disclosure.company(vendor: "gemini-plan") == "Google")
        #expect(Disclosure.recipient(spec: "aira:default") == AiraPlans.recipients)
    }

    @Test func itLooksForWorkspaceAccountsOrGemini() throws {
        let home = FileManager.default.temporaryDirectory.appendingPathComponent("aira-plans-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: home) }
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
        #expect(!AiraPlans.available(home: home))
        try FileManager.default.createDirectory(
            at: home.appendingPathComponent("Library/Application Support/AIRA/workspace/codex-accounts"),
            withIntermediateDirectories: true)
        #expect(AiraPlans.available(home: home))
    }
}
