#!/usr/bin/env bash
# Build the same native macOS application locally and in GitHub Actions.
set -euo pipefail
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"
if [[ "$(uname -s)" != Darwin ]]; then
    echo "macOS is required." >&2
    exit 1
fi
PYTHON="${WEIX_BUILD_PYTHON:-$PROJECT_DIR/venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then
    python3.12 -m venv "$PROJECT_DIR/venv"
fi
"$PYTHON" -m pip install -r backend/requirements.txt pyinstaller
(cd frontend && npm ci --no-audit --no-fund && npm run build)
mkdir -p build/macos-helper
cc -O2 -o build/macos-helper/mach_helper backend/app/core/mach_helper.c
"$PYTHON" -m PyInstaller --clean --noconfirm scripts/Weix-macOS.spec
codesign --verify --deep --strict --verbose=2 dist/Weix.app

# Check first launch with a new user's home directory.
SMOKE_HOME="$(mktemp -d)"
trap 'rm -rf "$SMOKE_HOME"' EXIT
env -u WEIX_CONFIG HOME="$SMOKE_HOME" DEEPSEEK_API_KEY='' WEIX_PACKAGE_SMOKE=1 \
    WEIX_SMOKE_RESULT="$SMOKE_HOME/smoke.txt" dist/Weix.app/Contents/MacOS/Weix
test "$(cat "$SMOKE_HOME/smoke.txt")" = ok

DMG_STAGE="$PROJECT_DIR/build/dmg-stage"
rm -rf "$DMG_STAGE"
mkdir -p "$DMG_STAGE"
ditto dist/Weix.app "$DMG_STAGE/Weix.app"
ln -s /Applications "$DMG_STAGE/Applications"
cp scripts/macos-first-launch.txt "$DMG_STAGE/首次使用.txt"
DMG_PATH="$PROJECT_DIR/dist/${WEIX_DMG_NAME:-Weix-macOS.dmg}"
hdiutil create -volname Weix -srcfolder "$DMG_STAGE" -ov -format UDZO "$DMG_PATH"
hdiutil verify "$DMG_PATH"

# The DMG must contain a complete .app and the Applications shortcut.  This
# catches a partially copied bundle before the artifact is published.
MOUNT_POINT="$(mktemp -d)"
cleanup_mount() { hdiutil detach "$MOUNT_POINT" >/dev/null 2>&1 || true; rmdir "$MOUNT_POINT" 2>/dev/null || true; }
trap 'cleanup_mount; rm -rf "$SMOKE_HOME"' EXIT
hdiutil attach -readonly -nobrowse -mountpoint "$MOUNT_POINT" "$DMG_PATH" >/dev/null
test -d "$MOUNT_POINT/Weix.app/Contents/MacOS"
test -x "$MOUNT_POINT/Weix.app/Contents/MacOS/Weix"
test -L "$MOUNT_POINT/Applications"
test -f "$MOUNT_POINT/首次使用.txt"
cleanup_mount

SIGNING_IDENTITY="${WEIX_MACOS_SIGNING_IDENTITY:-}"
if [[ -n "$SIGNING_IDENTITY" ]]; then
    codesign --force --sign "$SIGNING_IDENTITY" --timestamp "$DMG_PATH"
    codesign --verify --verbose=2 "$DMG_PATH"
fi

if [[ -n "$SIGNING_IDENTITY" && -n "${WEIX_APPLE_ID:-}" \
      && -n "${WEIX_APPLE_APP_PASSWORD:-}" && -n "${WEIX_APPLE_TEAM_ID:-}" ]]; then
    xcrun notarytool submit "$DMG_PATH" \
        --apple-id "$WEIX_APPLE_ID" --password "$WEIX_APPLE_APP_PASSWORD" \
        --team-id "$WEIX_APPLE_TEAM_ID" --wait
    xcrun stapler staple "$DMG_PATH"
    xcrun stapler validate "$DMG_PATH"
    spctl --assess --type open --context context:primary-signature --verbose=2 "$DMG_PATH"
    echo "DMG is signed and notarized."
elif [[ -n "$SIGNING_IDENTITY" ]]; then
    echo "WARNING: Developer ID signing is configured but notarization credentials are incomplete." >&2
    echo "         The DMG is signed but first launch still requires manual approval." >&2
else
    echo "NOTE: ad-hoc signed build; first launch requires System Settings -> Privacy & Security -> Open Anyway."
fi
echo "Built $DMG_PATH"
