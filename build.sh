#!/usr/bin/env bash
# Builds "Spotify Downloader.dmg" from scratch. Needs Python from python.org.
set -euo pipefail
cd "$(dirname "$0")"

NAME="Spotify Downloader"
APP="dist/$NAME.app"
VENV="venv-build"

PY=""
for v in 3.13 3.12 3.11; do
    p="/Library/Frameworks/Python.framework/Versions/$v/bin/python3"
    if [ -x "$p" ]; then PY="$p"; break; fi
done
if [ -z "$PY" ]; then
    echo "Install Python 3.13 from https://www.python.org/downloads/macos/ first." >&2
    exit 1
fi

echo "==> Installing dependencies"
rm -rf "$VENV" build dist
"$PY" -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip setuptools wheel
"$VENV/bin/pip" install -q -r requirements.txt py2app dmgbuild pytest

echo "==> Running tests"
"$VENV/bin/python" -m pytest -q

echo "==> Building the app"
"$VENV/bin/python" setup.py -q py2app > build.log 2>&1 || { tail -30 build.log; exit 1; }
# YouTube downloads need a JavaScript runtime, so ship one.
mkdir -p "$APP/Contents/Resources/bin"
cp "$VENV/bin/deno" "$APP/Contents/Resources/bin/deno"
# The licenses of what's inside have to travel with the app.
mkdir -p "$APP/Contents/Resources/licenses"
find "$VENV"/lib/python*/site-packages/*.dist-info -type f \( -iname "*licen*" -o -iname "copying*" \) | while read -r f; do
    package="${f#*site-packages/}"
    cp "$f" "$APP/Contents/Resources/licenses/${package%%.dist-info*} $(basename "$f")"
done
codesign --force --deep --sign - "$APP"
codesign --verify "$APP"

echo "==> Checking that the app starts"
"$APP/Contents/MacOS/$NAME" --help > /dev/null

echo "==> Building the disk image"
"$VENV/bin/dmgbuild" -s dmg_settings.py "$NAME" "$NAME.new.dmg" > /dev/null
mv -f "$NAME.new.dmg" "$NAME.dmg"
rm -f "$NAME.dmg.sig"
if [ -f "$HOME/.config/spotify-downloader/signing-key.pem" ]; then
    "$VENV/bin/python" sign.py "$NAME.dmg"
else
    echo "No signing key, so the app won't install this build as an update."
fi
rm -f build.log

du -sh "$APP" "$NAME.dmg"
