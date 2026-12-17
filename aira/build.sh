#!/bin/sh
# Builds AIRA Mini from this checkout (branch `aira` of the Freefall fork).
#
#   aira/build.sh             build a new version into ~/Library/Application Support/AIRA Mini/versions/<id>
#   aira/build.sh --install   ... then put it in /Applications/AIRA Mini.app (the old one goes to the Trash)
#   aira/build.sh --test      ... after upstream's and AIRA's Python tests pass on this checkout
#
# The checkout is never changed: a COPY of the tracked files is branded (aira/brand.py), built with upstream's own
# scripts/install.sh, signed with AIRA's certificate "AIRA Local Signing (this Mac)" (so macOS keeps Screen
# Recording, Accessibility, Microphone and Input Monitoring across builds), and renamed to AIRA Mini.app. The brain
# runs from that version's folder, so working on the checkout never touches the installed app.
set -eu
HERE="$(cd "$(dirname "$0")/.." && pwd)"
INSTALL=0
TEST=0
for a in "$@"; do
  case "$a" in
    --install) INSTALL=1 ;;
    --test) TEST=1 ;;
    *) echo "unknown option: $a"; exit 2 ;;
  esac
done
step() { printf '\n==> %s\n' "$1"; }
KEEP=""
GUARD=0
# install.sh records the brain's place in Freefall's support folder. Keep the installed Mini on its current brain
# until this version is actually installed, also when the build fails half way.
put_brain_back() {
  [ "$GUARD" = 1 ] || return 0
  GUARD=0
  if [ -n "$KEEP" ]; then cp "$KEEP" "$FF_SUPPORT/brain.json"; rm -f "$KEEP"; else rm -f "$FF_SUPPORT/brain.json"; fi
}
fail() { put_brain_back; printf '\nerror: %s\n' "$1" >&2; exit 1; }

SUPPORT="$HOME/Library/Application Support/AIRA Mini"
FF_SUPPORT="$HOME/Library/Application Support/Freefall"
ID="$(git -C "$HERE" rev-parse --short HEAD)$(git -C "$HERE" diff --quiet HEAD -- . ':!aira/build' || echo '-dirty')-$(date +%Y%m%d%H%M%S)"
V="$SUPPORT/versions/$ID"

if [ "$TEST" = 1 ]; then
  # Upstream's tests check upstream's own words ("Freefall ..."), so they run on this checkout, before branding:
  # they prove the AIRA changes break nothing. aira/tests check the branding itself.
  step "tests on the checkout (upstream's and AIRA's)"
  ( cd "$HERE" && { [ -x .venv/bin/python ] || uv venv --quiet --python 3.12 .venv; } \
    && uv pip install --quiet --python .venv/bin/python -e ".[dev]" \
    && .venv/bin/python -m pytest -q -p no:cacheprovider tests aira/tests ) || fail "tests failed"
fi

step "copy $ID"
mkdir -p "$V"
# Tracked and new (not ignored) files; the Windows/Linux clients, docs and pictures are not needed on this Mac.
( cd "$HERE" && git ls-files -z --cached --others --exclude-standard -- . ':!clients' ':!docs' ':!assets' ':!.github' ':!aira/build' \
  | tar -c --null -T - -f - ) | tar -x -f - -C "$V"

step "brand"
python3 "$V/aira/brand.py" "$V" | tail -3
python3 "$V/aira/brand.py" --check "$V" || fail "user-visible Freefall left (see above)"

step "icon"
AIRA_ICON="$HERE/../resources/icon.png"
if [ -f "$AIRA_ICON" ]; then
  SET="$(mktemp -d)/AppIcon.iconset"
  mkdir -p "$SET"
  for s in 16 32 128 256 512; do
    sips -z $s $s "$AIRA_ICON" --out "$SET/icon_${s}x${s}.png" >/dev/null
    sips -z $((s * 2)) $((s * 2)) "$AIRA_ICON" --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$SET" -o "$V/app/Resources/AppIcon.icns"
  echo "    AIRA's icon"
else
  echo "    (AIRA's icon not found at $AIRA_ICON; keeping upstream's)"
fi

step "sign with AIRA's certificate"
SIGN_ID="$(security find-certificate -c 'AIRA Local Signing (this Mac)' -Z 2>/dev/null | sed -n 's/^SHA-1 hash: *\([0-9A-F]\{40\}\)$/\1/p' | head -1)"
[ -n "$SIGN_ID" ] || fail "AIRA's signing certificate is missing (AIRA itself is signed with it)"
echo "    $SIGN_ID"

if [ -f "$FF_SUPPORT/brain.json" ]; then KEEP="$(mktemp)"; cp "$FF_SUPPORT/brain.json" "$KEEP"; fi
GUARD=1

step "build (upstream's installer, on the branded copy)"
( cd "$V" && FREEFALL_SIGNING=stable FREEFALL_SIGN_ID="$SIGN_ID" sh scripts/install.sh ) || fail "the build failed"

step "the branded brain starts"
"$V/.venv/bin/python" -c 'import freefall.server.session, freefall.providers.aira_plans, freefall.aira_handsfree' \
  || fail "the branded brain does not import"

put_brain_back

step "AIRA Mini.app"
B="$V/app/build"
rm -rf "$B/AIRA Mini.app"
mv "$B/Freefall.app" "$B/AIRA Mini.app"
mv "$B/AIRA Mini.app/Contents/MacOS/Freefall" "$B/AIRA Mini.app/Contents/MacOS/AIRA Mini"
# Her face for the companion cursor (AiraFace.swift), cut from the Sitting Aira portrait; the portrait stays out of git.
FACE="$HERE/../AIRA_ref/portraits/aira-portrait-512.png"
if [ -f "$FACE" ]; then
  T="$(mktemp -d)"
  sips -c 190 190 --cropOffset 215 158 "$FACE" --out "$T/crop.png" >/dev/null
  sips -z 96 96 "$T/crop.png" --out "$B/AIRA Mini.app/Contents/Resources/aira-face.png" >/dev/null
  rm -rf "$T"
  echo "    her face for the cursor"
fi
# The MIT licence of the project AIRA Mini is built on travels inside the app, as the licence asks.
cp "$V/LICENSE" "$B/AIRA Mini.app/Contents/Resources/LICENSE.txt"
codesign --force --options runtime --entitlements "$V/app/Resources/Freefall.entitlements" --sign "$SIGN_ID" "$B/AIRA Mini.app"
codesign --verify --strict "$B/AIRA Mini.app"
printf '%s\n' "$ID" > "$SUPPORT/last-build"
echo "    built $B/AIRA Mini.app"

if [ "$INSTALL" = 1 ]; then
  step "install"
  if pgrep -f "/Applications/AIRA Mini.app/Contents/MacOS/AIRA Mini" >/dev/null; then
    osascript -e 'tell application id "app.aira.mini" to quit' || true
    sleep 3
  fi
  if [ -d "/Applications/AIRA Mini.app" ]; then
    mv "/Applications/AIRA Mini.app" "$HOME/.Trash/AIRA Mini-before-$ID.app"
  fi
  ditto "$B/AIRA Mini.app" "/Applications/AIRA Mini.app"
  mkdir -p "$FF_SUPPORT"
  "$V/.venv/bin/python" -c 'import json, sys; json.dump({"python": sys.argv[1], "root": sys.argv[2]}, open(sys.argv[3], "w"), indent=2)' \
    "$V/.venv/bin/python" "$V" "$FF_SUPPORT/brain.json"
  printf '%s\n' "$ID" > "$SUPPORT/installed"
  # A path that stays the same across builds, for MCP setups outside AIRA (AIRA Workspace's bots):
  # "$SUPPORT/current/.venv/bin/python" -m freefall mcp
  ln -sfn "versions/$ID" "$SUPPORT/current"
  echo "    /Applications/AIRA Mini.app (brain: $V)"
fi

step "tidy"
rm -rf "$V/app/.build"  # the compiler's leftovers (about 260 MB); the app itself is in app/build
INSTALLED="$(cat "$SUPPORT/installed" 2>/dev/null || true)"
# The newest three versions stay (to go back to); older ones go to the Trash, never the installed one.
ls -1t "$SUPPORT/versions" | tail -n +4 | while read -r old; do
  [ "$old" = "$INSTALLED" ] || mv "$SUPPORT/versions/$old" "$HOME/.Trash/AIRA Mini version $old"
done
echo "    done"
