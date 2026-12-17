"""AIRA Mini branding (aira/brand.py): text is renamed, hidden data and code are not."""

import importlib.util
import plistlib
import py_compile
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("brand", ROOT / "aira" / "brand.py")
brand = importlib.util.module_from_spec(spec)
spec.loader.exec_module(brand)


def test_words_in_text_change_but_paths_and_names_do_not():
    r = brand.rename
    assert r("Quit Freefall") == "Quit AIRA Mini"
    assert r("Freefall's brain") == "AIRA Mini's brain"
    assert r("Open Freefall.app once") == "Open AIRA Mini.app once"
    assert r("/Applications/Freefall.app") == "/Applications/AIRA Mini.app"
    for keep in [
        "Logs/Freefall",
        "Library/Application Support/Freefall/readiness.json",
        "Freefall/brain.json",
        "Freefall-previous.app",
        ".Freefall-update.app",
        "seeFreefall",
        "FreefallDrawWindowsChanged",
        "ai.freefall.app",
    ]:
        assert r(keep) == keep, keep


def test_swift_only_literal_text_changes():
    src = '''import FreefallCore
// "Freefall" in a comment stays
/* "Freefall" /* nested */ stays */
let a = "Quit Freefall"
let b = "Version \\(Freefall.version). Freefall \\(x ? "Freefall" : "no")"
let dir = base.appendingPathComponent("Freefall")
let raw = #"Freefall says "hi" \\#(Freefall.name)"#
let multi = """
    Hi, I'm Freefall.
    "quoted" Freefall
    """
'''
    out = brand.brand_swift(src)
    assert "import FreefallCore" in out
    assert '// "Freefall" in a comment stays' in out
    assert '/* "Freefall" /* nested */ stays */' in out
    assert 'let a = "Quit AIRA Mini"' in out
    assert 'let b = "Version \\(Freefall.version). AIRA Mini \\(x ? "AIRA Mini" : "no")"' in out
    assert 'appendingPathComponent("Freefall")' in out
    assert '#"AIRA Mini says "hi" \\#(Freefall.name)"#' in out
    assert "Hi, I'm AIRA Mini." in out and '"quoted" AIRA Mini' in out


def test_python_only_strings_change_and_the_planner_is_aira():
    src = 'import freefall\nX = Freefall  # Freefall\nmsg = f"Freefall {Freefall.v} ok"\nP = """You are Freefall, an agent that"""\n'
    out = brand.brand_python(src)
    assert out.startswith("import freefall\nX = Freefall  # Freefall\n")
    assert 'f"AIRA Mini {Freefall.v} ok"' in out
    assert "You are AIRA (her small, fast form, AIRA Mini), an agent that" in out


def test_plist_gets_the_name_id_and_texts():
    data = plistlib.dumps(
        {
            "CFBundleName": "Freefall",
            "CFBundleIdentifier": "ai.freefall.app",
            "CFBundleExecutable": "Freefall",
            "NSMicrophoneUsageDescription": "Freefall listens while you hold the talk key.",
        }
    )
    p = plistlib.loads(brand.brand_plist(data))
    assert p["CFBundleName"] == p["CFBundleDisplayName"] == p["CFBundleExecutable"] == "AIRA Mini"
    assert p["CFBundleIdentifier"] == "app.aira.mini"
    assert p["NSMicrophoneUsageDescription"] == "AIRA Mini listens while you hold the talk key."


@pytest.mark.skipif(not (ROOT / "app" / "Sources").exists(), reason="needs the full tree")
def test_the_real_tree_brands_completely_and_still_compiles(tmp_path):
    tree = tmp_path / "tree"
    shutil.copytree(ROOT / "app" / "Sources", tree / "app" / "Sources")
    shutil.copytree(ROOT / "app" / "Resources", tree / "app" / "Resources")
    shutil.copytree(ROOT / "src" / "freefall", tree / "src" / "freefall")
    # The persona lines must exist upstream, or the planner would silently keep its old name.
    prompt = (tree / "src" / "freefall" / "brain" / "prompt.py").read_text()
    for old, _ in brand.PERSONA:
        assert old in prompt, old
    (tree / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "install.sh", tree / "scripts" / "install.sh")
    for rel, rules in brand.FILE_RULES.items():  # every exact rule still matches upstream (after the rename)
        raw = (ROOT / rel).read_text()
        text = (
            brand.brand_swift(raw)
            if rel.endswith(".swift")
            else brand.brand_python(raw)
            if rel.endswith(".py")
            else raw
        )
        for old, _ in rules:
            assert old in text, (rel, old)
    brand.brand_tree(tree)
    assert brand.leftovers(tree) == []
    assert (
        'Hi, I\'m AIRA. Hold the talk keys, or say \\"AIRA, …\\"'
        in (tree / "app/Sources/FreefallApp/AppState.swift").read_text()
    )
    settings = (tree / "app/Sources/FreefallApp/SettingsView.swift").read_text()
    assert "AIRA's small, fast form." in settings and "Based on Freefall" not in settings
    main = (tree / "app/Sources/FreefallApp/main.swift").read_text()
    assert "@objc func openFromAIRA(_ n: Notification)" in main and 'Notification.Name("app.aira.mini.open")' in main
    theme = (tree / "app/Sources/FreefallClient/UI/Theme.swift").read_text()
    assert "public static let canopy = dynamic(0x377CFF, 0x377CFF)" in theme
    assert "public static let surface = dynamic(0x0B1732, 0x0B1732)" in theme
    assert "0xFF6233" not in theme and "0xFF7246" not in theme  # upstream's orange is gone
    assert (
        "NSApp.appearance = NSAppearance(named: .darkAqua)" in (tree / "app/Sources/FreefallApp/main.swift").read_text()
    )
    onboarding = (tree / "app/Sources/FreefallApp/OnboardingStyle.swift").read_text()
    assert "static let actionHex = Pair(light: 0x6A3BE8, dark: 0x6A3BE8)" in onboarding
    assert "0xC93C12" not in onboarding
    assert '"releases_url": None}' in (tree / "src/freefall/update.py").read_text()
    assert 'TARGET="$ROOT[local-stt,voice]"' in (tree / "scripts/install.sh").read_text()
    assert (
        "You are AIRA (her small, fast form, AIRA Mini)"
        in (tree / "src" / "freefall" / "brain" / "prompt.py").read_text()
    )
    for f in (tree / "src" / "freefall").rglob("*.py"):
        py_compile.compile(str(f), doraise=True)
    swiftc = shutil.which("swiftc")
    if swiftc:
        for f in (tree / "app" / "Sources").rglob("*.swift"):
            r = subprocess.run([swiftc, "-parse", str(f)], capture_output=True, text=True)
            assert r.returncode == 0, f"{f}: {r.stderr[:400]}"


def _contrast(a: int, b: int) -> float:
    def lum(h: int) -> float:
        def ch(v: int) -> float:
            c = v / 255
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

        return 0.2126 * ch((h >> 16) & 0xFF) + 0.7152 * ch((h >> 8) & 0xFF) + 0.0722 * ch(h & 0xFF)

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_aira_night_colours_are_hers_and_every_text_stays_readable():
    n, ob = brand.NIGHT, {k: c for k, (_, c) in brand.OB_NIGHT.items()}
    # AIRA's tokens (AIRA: src/renderer/src/styles/tokens.css).
    assert (n["canopy"], n["canopyHi"], n["canopyDeep"], n["sky"]) == (0x377CFF, 0x12DFFF, 0x8852FF, 0xCC42F8)
    assert (n["ink"], n["ink2"], n["surface"], n["surfaceSunken"]) == (0xE9F1FF, 0xAABDDC, 0x0B1732, 0x070F22)
    # Upstream's own WCAG AA rule for onboarding (4.5:1), on AIRA's colours.
    pairs = [
        ("inkHex", "surfaceHex"),
        ("ink2Hex", "surfaceHex"),
        ("inkHex", "cardHex"),
        ("ink2Hex", "cardHex"),
        ("inkHex", "cardOnHex"),
        ("ink2Hex", "cardOnHex"),
        ("accentTextHex", "surfaceHex"),
        ("accentTextHex", "cardHex"),
        ("accentTextHex", "cardOnHex"),
        ("okHex", "cardHex"),
        ("okHex", "surfaceHex"),
        ("actionTextHex", "actionHex"),
    ]
    for text, on in pairs:
        assert _contrast(ob[text], ob[on]) >= 4.5, (text, on)
    assert _contrast(ob["heroInkHex"], brand.SKY_NIGHT[0]) >= 4.5
    # Text in the app: on its surfaces, and white on the primary buttons.
    for t in ("ink", "ink2", "ink3", "canopy", "canopyHi", "landed", "hold"):
        for on in ("surface", "surfaceSunken"):
            assert _contrast(n[t], n[on]) >= 4.5, (t, on)
    for stop in brand.BUTTON_NIGHT:
        assert _contrast(0xFFFFFF, stop) >= 4.5, hex(stop)
