#!/usr/bin/env bash
set -euo pipefail

# Builds an unsigned local macOS AgentScope.app launcher bundle + ZIP archive.
# Note: Distribution outside the local machine requires Apple Developer ID
# code signing (`codesign`) and notarization (`xcrun notarytool`).

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="0.5.0"
DIST_DIR="$ROOT_DIR/dist"
APP_DIR="$DIST_DIR/AgentScope.app"
CONTENTS="$APP_DIR/Contents"
MACOS_DIR="$CONTENTS/MacOS"
RES_DIR="$CONTENTS/Resources"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "Error: scripts/build_macos_app.sh must run on macOS." >&2
  exit 1
fi

rm -rf "$APP_DIR"
mkdir -p "$MACOS_DIR" "$RES_DIR"

cat > "$CONTENTS/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>AgentScope</string>
  <key>CFBundleDisplayName</key>
  <string>AgentScope</string>
  <key>CFBundleIdentifier</key>
  <string>dev.agentscope.observatory</string>
  <key>CFBundleVersion</key>
  <string>${VERSION}</string>
  <key>CFBundleShortVersionString</key>
  <string>${VERSION}</string>
  <key>CFBundleExecutable</key>
  <string>AgentScopeLauncher</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
EOF

cp "$ROOT_DIR/assets/AgentScope.svg" "$RES_DIR/AgentScope.svg"

cat > "$MACOS_DIR/AgentScopeLauncher" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:\$PATH"
REPO="$ROOT_DIR"
if [[ ! -x "\$REPO/.venv/bin/agentscope" ]]; then
  osascript -e 'display alert "AgentScope Setup Needed" message "Run bash scripts/install.sh in the repository first." as critical'
  exit 1
fi
exec "\$REPO/.venv/bin/agentscope" launch
EOF
chmod +x "$MACOS_DIR/AgentScopeLauncher"

echo "Built $APP_DIR (local unsigned launcher bundle)."
cd "$DIST_DIR"
rm -f "AgentScope-${VERSION}-macOS-local.zip"
ditto -c -k --sequesterRsrc --keepParent "AgentScope.app" "AgentScope-${VERSION}-macOS-local.zip"
shasum -a 256 "AgentScope-${VERSION}-macOS-local.zip" > "AgentScope-${VERSION}-macOS-local.zip.sha256"
echo "Archive: $DIST_DIR/AgentScope-${VERSION}-macOS-local.zip"
cat "$DIST_DIR/AgentScope-${VERSION}-macOS-local.zip.sha256"
