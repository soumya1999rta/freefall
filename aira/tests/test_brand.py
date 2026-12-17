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
    assert (
        "Based on Freefall by Walid Boulanouar (MIT)"
        in (tree / "app/Sources/FreefallApp/SettingsView.swift").read_text()
    )
    assert "0x43F3FF" in (tree / "app/Sources/FreefallClient/UI/Theme.swift").read_text()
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
