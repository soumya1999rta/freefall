#!/bin/sh
# Builds AIRA Mini from this checkout (branch `aira` of the Freefall fork).
#
#   aira/build.sh             build a new version into ~/Library/Application Support/AIRA Mini/versions/<id>
#   aira/build.sh --install   ... then put it in /Applications/AIRA Mini.app (the old one goes to the Trash)
#   aira/build.sh --test      ... and run the brain's Python tests on the branded copy first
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
fail() { printf '\nerror: %s\n' "$1" >&2; exit 1; }

SUPPORT="$HOME/Library/Application Support/AIRA Mini"
FF_SUPPORT="$HOME/Library/Application Support/Freefall"
ID="$(git -C "$HERE" rev-parse --short HEAD)$(git -C "$HERE" diff --quiet HEAD -- . ':!aira/build' || echo '-dirty')-$(date +%Y%m%d%H%M%S)"
V="$SUPPORT/versions/$ID"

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

# install.sh records the brain's place in Freefall's support folder. Keep the installed Mini on its current brain
# until this version is actually installed.
KEEP=""
if [ -f "$FF_SUPPORT/brain.json" ]; then KEEP="$(mktemp)"; cp "$FF_SUPPORT/brain.json" "$KEEP"; fi

step "build (upstream's installer, on the branded copy)"
( cd "$V" && FREEFALL_SIGNING=stable FREEFALL_SIGN_ID="$SIGN_ID" sh scripts/install.sh )

if [ "$TEST" = 1 ]; then
  step "brain tests on the branded copy"
  # uv's environments have no pip (as in upstream's Makefile: pip first, then uv).
  ( cd "$V" && { .venv/bin/python -m pip install --quiet --disable-pip-version-check -e ".[dev]" 2>/dev/null \
      || uv pip install --quiet --python .venv/bin/python -e ".[dev]"; } \
    && .venv/bin/python -m pytest -q -p no:cacheprovider tests aira/tests ) || fail "tests failed"
fi

if [ -n "$KEEP" ]; then cp "$KEEP" "$FF_SUPPORT/brain.json"; rm -f "$KEEP"; elif [ "$INSTALL" = 0 ]; then rm -f "$FF_SUPPORT/brain.json"; fi

step "AIRA Mini.app"
B="$V/app/build"
rm -rf "$B/AIRA Mini.app"
mv "$B/Freefall.app" "$B/AIRA Mini.app"
mv "$B/AIRA Mini.app/Contents/MacOS/Freefall" "$B/AIRA Mini.app/Contents/MacOS/AIRA Mini"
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
  echo "    /Applications/AIRA Mini.app (brain: $V)"
fi
