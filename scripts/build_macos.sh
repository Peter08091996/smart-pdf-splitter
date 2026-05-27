#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

python3 -m venv .venv-build
source .venv-build/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m PyInstaller --clean --noconfirm packaging/SmartPDFSplitter-macos.spec

APP_PATH="dist/Smart PDF Splitter.app"
DMG_PATH="dist/SmartPDFSplitter-mac.dmg"
STAGING_DIR="$(mktemp -d /private/tmp/smartpdfsplitter.XXXXXX)"
STAGED_APP="$STAGING_DIR/Smart PDF Splitter.app"

if [[ -d "$APP_PATH" ]]; then
  ditto --noextattr --norsrc "$APP_PATH" "$STAGED_APP"
  xattr -cr "$STAGED_APP"
  codesign --force --deep --sign - "$STAGED_APP"
  hdiutil create -volname "Smart PDF Splitter" -srcfolder "$STAGED_APP" -ov -format UDZO "$DMG_PATH"
  hdiutil verify "$DMG_PATH"
  echo "Created $DMG_PATH"
else
  echo "Missing $APP_PATH" >&2
  exit 1
fi
