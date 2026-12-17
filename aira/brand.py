#!/usr/bin/env python3
"""AIRA Mini branding, applied to a COPY of the Freefall tree when AIRA Mini is built.

The fork's branch ``aira`` keeps upstream's files as they are (so ``git merge upstream/main`` stays clean); this
tool turns a copy into AIRA Mini:

* In the text of string literals only (Swift and Python), the word ``Freefall`` becomes ``AIRA Mini``. Code names
  (``FreefallCore``, ``Freefall.version``), comments, file and folder names (``Application Support/Freefall``,
  ``Logs/Freefall``, ``Freefall-previous.app``) and the Keychain service stay as they are: they are hidden data, and
  renaming them would orphan what is already stored.
* The planner introduces herself as AIRA.
* The app's Info.plist gets AIRA Mini's name, bundle id and permission texts.

Usage: ``brand.py TREE`` rewrites the copy in place and prints what changed; ``brand.py --check TREE`` lists any
user-visible ``Freefall`` that is left (exit 1 when there is one).
"""

from __future__ import annotations

import io
import plistlib
import re
import sys
import tokenize
from pathlib import Path

APP_NAME = "AIRA Mini"
BUNDLE_ID = "app.aira.mini"

# The word, unless it is part of a path, a file name or a dotted/dashed name.
WORD = re.compile(r"(?<![/.\-\w])(?<!Based on )Freefall(?![/\-\w]|\.(?!app\b|dmg\b)\w)")

# The planner's first words (checked by tests: these must exist upstream, or the brand would silently fall back).
PERSONA = [
    ("You are Freefall, an agent", "You are AIRA (her small, fast form, AIRA Mini), an agent"),
    ("You are Freefall in Guide mode", "You are AIRA in Guide mode"),
]


# Exact changes in single files, applied after the rename. Every `old` must exist (aira/tests checks it), so an upstream
# change can never make a rule silently do nothing.
FILE_RULES: dict[str, list[tuple[str, str]]] = {
    # AIRA's night look: see NIGHT and night_rules() below (added to FILE_RULES there).
    # She is AIRA; "Mini" is only the app.
    "app/Sources/FreefallApp/AppState.swift": [
        (
            "Hi, I'm AIRA Mini. Hold the talk keys and tell me what to do.",
            'Hi, I\'m AIRA. Hold the talk keys, or say \\"AIRA, …\\", and tell me what to do.',
        ),
    ],
    "app/Sources/FreefallApp/SettingsView.swift": [
        (
            "Version \\(Freefall.version). Open source, model-agnostic.",
            "Version \\(Freefall.version). AIRA's small, fast form.",
        ),
    ],
    # Hands-free "AIRA, …" listens in the brain: it needs the microphone library (upstream's `voice` extra).
    "scripts/install.sh": [('TARGET="$ROOT[local-stt]"', 'TARGET="$ROOT[local-stt,voice]"')],
    # Updates come through AIRA (AIRA › AIRA Mini › Check for updates), never from upstream's releases.
    "src/freefall/update.py": [
        ('"releases_url": feed.releases_page}', '"releases_url": None}'),
        (
            '"This build has no update key, so it cannot verify updates. Download new versions "\n            "from the releases page."',
            '"AIRA Mini is updated by AIRA: open AIRA, then AIRA Mini, then Check for updates."',
        ),
    ],
}


# ----------------------------------------------------------------------------------------------- AIRA's night look

# AIRA's own colours (AIRA: src/renderer/src/styles/tokens.css). AIRA is always night, so Mini is too: the same value
# in light and dark, and the app runs in dark mode (main.swift rule below) so system controls match.
NIGHT = {
    "canopy": 0x377CFF,  # electric blue: the main accent (switches, dots, focus, the cursor)
    "canopyHi": 0x12DFFF,  # cyan: highlights, the top of the cursor's gradient
    "canopyDeep": 0x8852FF,  # violet
    "sky": 0xCC42F8,  # magenta
    "hold": 0xFFB766,  # amber: waiting for him
    "holdDeep": 0xF59E42,
    "cutaway": 0xFF5C8A,  # error
    "landed": 0x22F44B,  # done (AIRA's "online" green)
    "ink": 0xE9F1FF,
    "ink2": 0xAABDDC,
    "ink3": 0x8A9CC2,
    "surface": 0x0B1732,
    "surfaceSunken": 0x070F22,
}
# Upstream's values for each palette line (every one must exist upstream: aira/tests checks it).
_UPSTREAM_PALETTE = {
    "canopy": "0xFF6233, 0xFF7246",
    "canopyHi": "0xFF8F61, 0xFF9C73",
    "canopyDeep": "0xE34A1C, 0xF0582B",
    "sky": "0x5E9BFF, 0x7EAFFF",
    "hold": "0xF2A600, 0xFFBB2E",
    "holdDeep": "0xD48A00, 0xE8A010",
    "cutaway": "0xE3365A, 0xFF5577",
    "landed": "0x1FA971, 0x38C98B",
    "ink": "0x15171C, 0xF3F4F7",
    "ink2": "0x5A606C, 0xA4A9B5",
    "ink3": "0x8C919C, 0x6D7380",
    "surface": "0xFFFFFF, 0x1D1F26",
    "surfaceSunken": "0xF2F3F5, 0x15171C",
}
# Translucent ones: (upstream values, AIRA colour, alpha). AIRA's glass border is rgba(118,150,255,.28).
_UPSTREAM_ALPHA = {
    "canopySoft": ("0xFF6233, 0xFF7246, la: 0.12, da: 0.16", 0x377CFF, 0.18),
    "hairline": ("0x15171C, 0xFFFFFF, la: 0.10, da: 0.09", 0x7696FF, 0.28),
    "hairlineStrong": ("0x15171C, 0xFFFFFF, la: 0.16, da: 0.16", 0x9678FF, 0.55),
    "materialTint": ("0xFFFFFF, 0x1E2028, la: 0.72, da: 0.78", 0x0B1732, 0.84),
}
# Onboarding's colour pairs (OnboardingStyle.swift): upstream "Pair(light:, dark:)" text → AIRA's colour.
OB_NIGHT = {
    "inkHex": ("Pair(light: 0x15171C, dark: 0xF3F4F7)", 0xE9F1FF),
    "ink2Hex": ("Pair(light: 0x50555F, dark: 0xB4B9C4)", 0xAABDDC),
    "surfaceHex": ("Pair(light: 0xFFFFFF, dark: 0x17191F)", 0x0B1732),
    "cardHex": ("Pair(light: 0xF6F7F9, dark: 0x22252D)", 0x13224A),
    "cardOnHex": ("Pair(light: 0xFFF3EE, dark: 0x3A2620)", 0x1E2A66),
    "actionHex": ("Pair(light: 0xC93C12, dark: 0xC93C12)", 0x6A3BE8),
    "actionTextHex": ("Pair(light: 0xFFFFFF, dark: 0xFFFFFF)", 0xFFFFFF),
    "accentTextHex": ("Pair(light: 0xB33A10, dark: 0xFF9A78)", 0x12DFFF),
    "okHex": ("Pair(light: 0x137A50, dark: 0x4FD39A)", 0x4FD39A),
    "lineHex": ("Pair(light: 0xD5D8DE, dark: 0x3A3E48)", 0x2A3A6E),
    "heroInkHex": ("Pair(light: 0x15171C, dark: 0xFFFFFF)", 0xFFFFFF),
}
# The night sky behind onboarding's big words (top to bottom), in both modes.
SKY_NIGHT = [0x070F22, 0x14235A, 0x3A2A8A, 0x6A3BC9]
# Primary buttons: AIRA's send-button gradient (blue to violet), deep enough for white text.
BUTTON_NIGHT = (0x4566F0, 0x7A45F0, 0x5E2FD8)  # leading, trailing, trailing while pressed


def _hex(v: int) -> str:
    return f"0x{v:06X}"


def night_rules() -> dict[str, list[tuple[str, str]]]:
    theme = [
        (
            f"public static let {k} = dynamic({old})",
            f"public static let {k} = dynamic({_hex(NIGHT[k])}, {_hex(NIGHT[k])})",
        )
        for k, old in _UPSTREAM_PALETTE.items()
    ]
    theme += [
        (
            f"public static let {k} = dynamic({old})",
            f"public static let {k} = dynamic({_hex(c)}, {_hex(c)}, la: {a}, da: {a})",
        )
        for k, (old, c, a) in _UPSTREAM_ALPHA.items()
    ]
    theme += [
        (
            "public static let stratos = Color(nsColor: NSColor(hex: 0x0E1222))",
            "public static let stratos = Color(nsColor: NSColor(hex: 0x050A18))",
        ),
        (
            "[Color(nsColor: NSColor(hex: 0x8DB3EC)), Color(nsColor: NSColor(hex: 0xC9D3EA)), "
            "Color(nsColor: NSColor(hex: 0xF6C9A8)), Color(nsColor: NSColor(hex: 0xF4A27C))]",
            "[" + ", ".join(f"Color(nsColor: NSColor(hex: {_hex(c)}))" for c in SKY_NIGHT) + "]",
        ),
    ]
    sky = "[" + ", ".join(_hex(c) for c in SKY_NIGHT) + "]"
    onboarding = [
        (f"static let {k} = {old}", f"static let {k} = Pair(light: {_hex(c)}, dark: {_hex(c)})")
        for k, (old, c) in OB_NIGHT.items()
    ]
    onboarding += [
        (
            "static let skyLight: [UInt32] = [0xA9C6F2, 0xD3DCEF, 0xF8D9C2, 0xF6BE9E]",
            f"static let skyLight: [UInt32] = {sky}",
        ),
        (
            "static let skyDark: [UInt32] = [0x121A33, 0x1E2747, 0x3B2E4A, 0x5A3542]",
            f"static let skyDark: [UInt32] = {sky}",
        ),
    ]
    lead, trail, pressed = BUTTON_NIGHT
    return {
        "app/Sources/FreefallClient/UI/Theme.swift": theme,
        "app/Sources/FreefallApp/OnboardingStyle.swift": onboarding,
        "app/Sources/FreefallApp/Components.swift": [
            (
                ".fill(LinearGradient(colors: [P.canopyHi, configuration.isPressed ? P.canopyDeep : P.canopy], "
                "startPoint: .top, endPoint: .bottom)))",
                f".fill(LinearGradient(colors: [Color(nsColor: NSColor(hex: {_hex(lead)})), Color(nsColor: NSColor(hex: "
                f"configuration.isPressed ? {_hex(pressed)} : {_hex(trail)}))], startPoint: .leading, endPoint: .trailing)))",
            ),
        ],
        "app/Sources/FreefallApp/main.swift": [
            (
                "    func applicationDidFinishLaunching(_ n: Notification) {\n",
                "    func applicationDidFinishLaunching(_ n: Notification) {\n"
                "        NSApp.appearance = NSAppearance(named: .darkAqua)  // always night, like AIRA\n"
                "        DistributedNotificationCenter.default().addObserver(self, selector: #selector(openFromAIRA(_:)), "
                'name: Notification.Name("app.aira.mini.open"), object: nil)\n',
            ),
            (
                "        w.styleMask = style\n        w.title = title\n",
                "        w.styleMask = style\n        w.title = title\n        w.backgroundColor = NSColor(hex: 0x070F22)\n",
            ),
            (
                '    @objc func openSettingsWindow() { show("settings") }\n',
                '    @objc func openSettingsWindow() { show("settings") }\n'
                "    /// AIRA › AIRA Mini › Settings: opens this app's own Settings or History window.\n"
                '    @objc func openFromAIRA(_ n: Notification) { show((n.object as? String) == "history" ? "history" : "settings") }\n',
            ),
            (
                "NSColor(srgbRed: 1, green: 0.384, blue: 0.2, alpha: 1).setFill()",
                "NSColor(srgbRed: 0.071, green: 0.875, blue: 1, alpha: 1).setFill()",  # AIRA's cyan dot while working
            ),
        ],
        "app/Sources/FreefallApp/SettingsView.swift": [
            (
                "            .formStyle(.grouped)\n            .toggleStyle(CanopySwitch())\n",
                "            .formStyle(.grouped)\n            .scrollContentBackground(.hidden)\n"
                "            .background(P.surfaceSunken)\n            .toggleStyle(CanopySwitch())\n",
            ),
            (
                "            .navigationSplitViewColumnWidth(170)\n",
                "            .scrollContentBackground(.hidden)\n            .background(P.surface)\n"
                "            .navigationSplitViewColumnWidth(170)\n",
            ),
        ],
        "app/Sources/FreefallApp/PopoverView.swift": [
            (
                ".background(P.surface.opacity(Theme.Accessibility.reduceTransparency ? 1 : 0))",
                ".background(P.surface.opacity(Theme.Accessibility.reduceTransparency ? 1 : 0.9))",
            ),
        ],
    }


for _path, _rules in night_rules().items():
    FILE_RULES.setdefault(_path, []).extend(_rules)

# Exact names that are not hidden data: where the app itself is installed.
EXACT = [("Applications/Freefall.app", f"Applications/{APP_NAME}.app"), ("open -a Freefall", f"open -a '{APP_NAME}'")]


def rename(text: str) -> str:
    """The rename inside one piece of literal text."""
    for old, new in EXACT:
        text = text.replace(old, new)
    return WORD.sub(APP_NAME, text)


# ----------------------------------------------------------------------------------------------- Python


def brand_python(src: str) -> str:
    """Renames inside string literals (and f-string text) only; everything else is left byte for byte."""
    spans: list[tuple[int, int]] = []
    lines = src.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))

    def pos(row: int, col: int) -> int:
        return offsets[row - 1] + col

    kinds = {tokenize.STRING}
    for name in ("FSTRING_MIDDLE", "TSTRING_MIDDLE"):
        if hasattr(tokenize, name):
            kinds.add(getattr(tokenize, name))
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type in kinds:
            spans.append((pos(*tok.start), pos(*tok.end)))
    out, last = [], 0
    for a, b in spans:
        out.append(src[last:a])
        out.append(rename(src[a:b]))
        last = b
    out.append(src[last:])
    text = "".join(out)
    for old, new in PERSONA:
        text = text.replace(old.replace("Freefall", APP_NAME), new)
    return text


# ----------------------------------------------------------------------------------------------- Swift


def swift_literal_spans(src: str) -> list[tuple[int, int, str]]:
    """(start, end, code before) of the TEXT parts of Swift string literals (interpolations are code)."""
    spans: list[tuple[int, int, str]] = []
    i, n = 0, len(src)
    # Stack of contexts: ('code', paren_depth) or ('str', closing, hashes)
    stack: list[tuple] = [("code", 0)]
    seg_start = -1
    while i < n:
        top = stack[-1]
        c = src[i]
        if top[0] == "code":
            if src.startswith("//", i):
                j = src.find("\n", i)
                i = n if j < 0 else j
                continue
            if src.startswith("/*", i):
                depth, i = 1, i + 2
                while i < n and depth:
                    if src.startswith("/*", i):
                        depth, i = depth + 1, i + 2
                    elif src.startswith("*/", i):
                        depth, i = depth - 1, i + 2
                    else:
                        i += 1
                continue
            m = re.compile(r'(#*)("""|")').match(src, i)
            if m:
                hashes, quote = m.group(1), m.group(2)
                i = m.end()
                stack.append(("str", quote + hashes, hashes, i))
                seg_start = i
                continue
            if c == "(":
                stack[-1] = ("code", top[1] + 1)
            elif c == ")":
                if top[1] == 0 and len(stack) > 1:
                    # end of an interpolation: back to the string
                    stack.pop()
                    seg_start = i + 1
                    i += 1
                    continue
                stack[-1] = ("code", top[1] - 1)
            i += 1
            continue
        # inside a string
        closing, hashes = top[1], top[2]
        if src.startswith("\\" + hashes + "(", i):
            spans.append((seg_start, i, src[max(0, top[3] - 80) : top[3]]))
            i += len(hashes) + 2
            stack.append(("code", 0))
            continue
        if c == "\\" and not hashes:
            i += 2
            continue
        if src.startswith(closing, i):
            spans.append((seg_start, i, src[max(0, top[3] - 80) : top[3]]))
            i += len(closing)
            stack.pop()
            continue
        i += 1
    return spans


def brand_swift(src: str) -> str:
    out, last = [], 0
    for a, b, before in swift_literal_spans(src):
        out.append(src[last:a])
        piece = src[a:b]
        # A folder name handed to FileManager is hidden data: keep it.
        if not re.search(r"appendingPathComponent\(\s*#*\"*$", before):
            piece = rename(piece)
        out.append(piece)
        last = b
    out.append(src[last:])
    return "".join(out)


# ----------------------------------------------------------------------------------------------- Info.plist


def brand_plist(data: bytes) -> bytes:
    p = plistlib.loads(data)
    p["CFBundleName"] = APP_NAME
    p["CFBundleDisplayName"] = APP_NAME
    p["CFBundleIdentifier"] = BUNDLE_ID
    p["CFBundleExecutable"] = APP_NAME
    for k, v in list(p.items()):
        if k.startswith("NS") and k.endswith("UsageDescription") and isinstance(v, str):
            p[k] = rename(v)
    p["AIRABasedOn"] = "Freefall by Walid Boulanouar (MIT)"
    return plistlib.dumps(p)


# ----------------------------------------------------------------------------------------------- tree


def files(tree: Path):
    yield from sorted((tree / "app" / "Sources").rglob("*.swift"))
    yield from sorted((tree / "src" / "freefall").rglob("*.py"))


def brand_tree(tree: Path) -> list[str]:
    changed = []
    for f in files(tree):
        src = f.read_text(encoding="utf-8")
        new = brand_swift(src) if f.suffix == ".swift" else brand_python(src)
        if new != src:
            f.write_text(new, encoding="utf-8")
            changed.append(str(f.relative_to(tree)))
    for rel, rules in FILE_RULES.items():
        f = tree / rel
        text = f.read_text(encoding="utf-8")
        for old, new in rules:
            if old not in text:
                raise SystemExit(f"brand rule no longer matches {rel}: {old[:80]!r} (update aira/brand.py)")
            text = text.replace(old, new)
        f.write_text(text, encoding="utf-8")
        if rel not in changed:
            changed.append(rel)
    plist = tree / "app" / "Resources" / "Freefall-Info.plist"
    plist.write_bytes(brand_plist(plist.read_bytes()))
    changed.append(str(plist.relative_to(tree)))
    return changed


def leftovers(tree: Path) -> list[str]:
    """User-visible Freefall that the rename did not reach (paths and code names excluded)."""
    found = []
    for f in files(tree):
        src = f.read_text(encoding="utf-8")
        if f.suffix == ".swift":
            pieces = [(src[a:b], before) for a, b, before in swift_literal_spans(src)]
            pieces = [(t, bf) for t, bf in pieces if not re.search(r"appendingPathComponent\(\s*#*\"*$", bf)]
        else:
            pieces = []
            for tok in tokenize.generate_tokens(io.StringIO(src).readline):
                if tok.type == tokenize.STRING or tokenize.tok_name.get(tok.type, "").endswith("STRING_MIDDLE"):
                    pieces.append((tok.string, ""))
        for text, _ in pieces:
            if WORD.search(text):
                found.append(f"{f.relative_to(tree)}: {text[:100]!r}")
    return found


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "--check":
        left = leftovers(Path(argv[1]))
        print("\n".join(left) if left else "no user-visible Freefall left")
        return 1 if left else 0
    if len(argv) != 1:
        print(__doc__)
        return 2
    tree = Path(argv[0])
    if (tree / ".git").exists():
        print("refusing to brand a git checkout: brand a copy (aira/build.sh makes one)", file=sys.stderr)
        return 2
    for c in brand_tree(tree):
        print("branded", c)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
