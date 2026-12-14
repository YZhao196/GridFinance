#!/usr/bin/env bash
# Build the macOS app and a drag-to-Applications DMG.
#
#   ./scripts/build_macos.sh                              # ad-hoc signed, for this Mac
#   MACOS_SIGN_IDENTITY="Developer ID Application: …" \
#     MACOS_NOTARY_PROFILE="gridfinance" ./scripts/build_macos.sh   # signed and notarised
#
# Requires macOS 12+, Xcode command-line tools (sips, iconutil, codesign, hdiutil) and
# Node for the frontend unless SKIP_FRONTEND=1. The built frontend is committed, so a
# release build can skip Node entirely.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

BUILD="$ROOT/build/mac"
VENV="$BUILD/venv"
PY="$VENV/bin/python"
DIST="$ROOT/dist"
APP="$DIST/GridFinance.app"
SPECDIR="$ROOT/macos"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "This script builds a macOS app; run it on macOS." >&2
  exit 1
fi

if [[ ! -x "$PY" ]]; then
  python3 -m venv "$VENV"
fi
"$PY" -m pip install -q --upgrade pip
"$PY" -m pip install -q -e ".[all]" pyinstaller pillow

VERSION="$("$PY" -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')"
ARCH="$(uname -m)"
echo "Building GridFinance $VERSION for macOS $ARCH"
"$PY" -c "import anthropic, openai, pdfplumber, mcp, webview"
"$PY" -c "import webview.platforms.cocoa" || {
  echo "pyobjc's Cocoa bridge is missing; the [all] extra did not install cleanly." >&2
  exit 1
}

if [[ "${SKIP_FRONTEND:-0}" != "1" ]]; then
  (
    cd frontend
    npm ci
    npm run build
  )
fi
if [[ ! -f "$ROOT/finance_tool/static/index.html" ]]; then
  echo "The frontend has not been built; run npm ci && npm run build in frontend/." >&2
  exit 1
fi

"$PY" scripts/make_icon.py

# .icns from the 1024px render: a full iconset, then iconutil.
ICONSET="$BUILD/GridFinance.iconset"
rm -rf "$ICONSET"
mkdir -p "$ICONSET"
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" windows/GridFinance-1024.png \
    --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
  sips -z "$((size * 2))" "$((size * 2))" windows/GridFinance-1024.png \
    --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$SPECDIR/GridFinance.icns"

rm -rf "$APP" "$DIST/GridFinance"
"$PY" -m PyInstaller --noconfirm --clean \
  --distpath "$DIST" --workpath "$BUILD/pyinstaller" "$SPECDIR/GridFinance.spec"

if [[ ! -d "$APP" ]]; then
  echo "PyInstaller did not produce $APP." >&2
  exit 1
fi

IDENTITY="${MACOS_SIGN_IDENTITY:--}"
if [[ "$IDENTITY" == "-" ]]; then
  echo "Signing ad-hoc (this app will run on this Mac only)."
  codesign --force --deep --sign - "$APP"
else
  echo "Signing with $IDENTITY"
  codesign --force --deep --options runtime \
    --entitlements "$SPECDIR/entitlements.plist" \
    --timestamp --sign "$IDENTITY" "$APP"
fi
codesign --verify --deep --strict "$APP"

# Stable name, so releases/latest/download/GridFinance-macos-<arch>.dmg always resolves to
# the newest release and the site never has to be told a version.
DMG="$DIST/GridFinance-macos-${ARCH}.dmg"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
rm -f "$DMG"
hdiutil create -volname "GridFinance" -srcfolder "$STAGE" \
  -ov -format UDZO "$DMG" >/dev/null

if [[ -n "${MACOS_NOTARY_PROFILE:-}" ]]; then
  if [[ "$IDENTITY" == "-" ]]; then
    echo "A notary profile needs a Developer ID signature; skipping notarisation." >&2
  else
    xcrun notarytool submit "$DMG" --keychain-profile "$MACOS_NOTARY_PROFILE" --wait
    xcrun stapler staple "$DMG"
  fi
fi

(
  cd "$DIST"
  shasum -a 256 "$(basename "$DMG")" "$(basename "$APP")/Contents/MacOS/GridFinance" \
    > SHA256SUMS-macos.txt
)

echo ""
echo "App:     $APP"
echo "Installer: $DMG ($(( $(stat -f%z "$DMG") / 1024 / 1024 )) MB)"
echo "Checksums: $DIST/SHA256SUMS-macos.txt"
