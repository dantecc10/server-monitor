#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

VERSION="${VERSION:-dev}"
ARCH="${ARCH:-x86_64}"
export ARCH
ARTIFACT="${ARTIFACT:-ServerMonitor-${VERSION}-x86_64.AppImage}"

echo "==> Installing build dependencies"
PY=python3
if [ -x "$ROOT/.venv/bin/python" ]; then
  PY="$ROOT/.venv/bin/python"
fi
"$PY" -m pip install "setuptools<81" pyinstaller >/dev/null 2>&1 || true
"$PY" -m pip install -r requirements.txt >/dev/null 2>&1 || true

echo "==> Building with PyInstaller ($VERSION)"
"$PY" -m PyInstaller --noconfirm --clean \
  --name server-monitor \
  --paths . \
  --hidden-import gi \
  --hidden-import cairo \
  --hidden-import matplotlib.backends.backend_gtk3agg \
  --hidden-import jaraco \
  --hidden-import jaraco.context \
  --hidden-import jaraco.functools \
  --hidden-import jaraco.classes \
  --add-data "server_monitor/ui/web/static:server_monitor/ui/web/static" \
  packaging/entrypoint.py

echo "==> Preparing AppDir"
APPDIR="$ROOT/AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/share/applications" \
         "$APPDIR/usr/share/icons/hicolor/256x256/apps"
cp -r dist/server-monitor/* "$APPDIR/usr/bin/"
cp packaging/appimage/AppRun "$APPDIR/AppRun"
cp packaging/appimage/server-monitor.desktop "$APPDIR/server-monitor.desktop"
cp packaging/appimage/server-monitor.desktop "$APPDIR/usr/share/applications/"
cp packaging/appimage/server-monitor.png "$APPDIR/server-monitor.png"
cp packaging/appimage/server-monitor.png \
   "$APPDIR/usr/share/icons/hicolor/256x256/apps/server-monitor.png"
chmod +x "$APPDIR/AppRun"

echo "==> Downloading appimagetool"
TOOL="${APPIMAGETOOL:-$ROOT/appimagetool-x86_64.AppImage}"
if [ ! -f "$TOOL" ]; then
  curl -L -o "$TOOL" \
    https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x "$TOOL"
fi

echo "==> Building AppImage: $ARTIFACT"
"$TOOL" --appimage-extract-and-run "$APPDIR" "$ROOT/$ARTIFACT"
sha256sum "$ROOT/$ARTIFACT" > "$ROOT/checksums.txt"
echo "Done: $ROOT/$ARTIFACT"
