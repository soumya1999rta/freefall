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
    # AIRA's colours (her app: cyan #43f3ff on dark, teal #007f91 on light, purple as the second accent).
    "app/Sources/FreefallClient/UI/Theme.swift": [
        ("canopy = dynamic(0xFF6233, 0xFF7246)", "canopy = dynamic(0x007F91, 0x14B8C8)"),
        ("canopyHi = dynamic(0xFF8F61, 0xFF9C73)", "canopyHi = dynamic(0x2FA9B8, 0x43F3FF)"),
        ("canopyDeep = dynamic(0xE34A1C, 0xF0582B)", "canopyDeep = dynamic(0x006473, 0x0E9AAA)"),
        (
            "canopySoft = dynamic(0xFF6233, 0xFF7246, la: 0.12, da: 0.16)",
            "canopySoft = dynamic(0x007F91, 0x43F3FF, la: 0.12, da: 0.16)",
        ),
        ("sky = dynamic(0x5E9BFF, 0x7EAFFF)", "sky = dynamic(0x5B3FD6, 0x9A7BFF)"),
        (
            "[Color(nsColor: NSColor(hex: 0x8DB3EC)), Color(nsColor: NSColor(hex: 0xC9D3EA)), Color(nsColor: NSColor(hex: 0xF6C9A8)), Color(nsColor: NSColor(hex: 0xF4A27C))]",
            "[Color(nsColor: NSColor(hex: 0x7FD8E8)), Color(nsColor: NSColor(hex: 0xB9E9F2)), Color(nsColor: NSColor(hex: 0xC9B8F5)), Color(nsColor: NSColor(hex: 0x9A7BFF))]",
        ),
    ],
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
            "Version \\(Freefall.version). AIRA's small, fast form. Based on Freefall by Walid Boulanouar (MIT).",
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
