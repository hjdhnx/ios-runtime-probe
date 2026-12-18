#!/bin/bash
# Fetch and verify the pinned Node.js 24 (nodejs-mobile) and CPython 3.12
# (Python-Apple-support) iOS XCFrameworks into ios/.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CACHE="$ROOT/build/cache"
mkdir -p "$CACHE" "$ROOT/ios"

PY_URL="https://github.com/beeware/Python-Apple-support/releases/download/3.12-b14/Python-3.12-iOS-support.b14.tar.gz"
PY_SHA="60eea051ebccdca4fd87121ac61e901fcb1fdfca4220b74f8b743e57afe82d8c"
PY_TAR="$CACHE/Python-3.12-iOS-support.b14.tar.gz"

NODE_URL="https://github.com/fogtape/nodejs-mobile/releases/download/v24.22.1-0/nodejs-mobile-ios-lite-24.22.1-0.zip"
NODE_SHA="d973f3c6b836834d3a6dbd6b0462aaebf7bb7e914661f38ff937bf1f84fc35ad"
NODE_ZIP="$CACHE/nodejs-mobile-ios-lite-24.22.1-0.zip"

fetch() {
  local url="$1" out="$2" sha="$3"
  if [ -f "$out" ] && echo "$sha  $out" | shasum -a 256 -c - >/dev/null 2>&1; then
    echo "cached: $out"
    return
  fi
  echo "downloading: $url"
  curl -fL --retry 5 --retry-delay 3 -C - -o "$out" "$url"
  echo "$sha  $out" | shasum -a 256 -c -
}

fetch "$PY_URL" "$PY_TAR" "$PY_SHA"
fetch "$NODE_URL" "$NODE_ZIP" "$NODE_SHA"

rm -rf "$ROOT/build/python_support" "$ROOT/build/node_support"
mkdir -p "$ROOT/build/python_support" "$ROOT/build/node_support"

tar -xzf "$PY_TAR" -C "$ROOT/build/python_support"
unzip -q "$NODE_ZIP" -d "$ROOT/build/node_support"

rm -rf "$ROOT/ios/Python.xcframework" "$ROOT/ios/NodeMobile.xcframework"
mv "$ROOT/build/python_support/Python.xcframework" "$ROOT/ios/Python.xcframework"
mv "$ROOT/build/node_support/NodeMobile.xcframework" "$ROOT/ios/NodeMobile.xcframework"

echo "--- Python.xcframework ---"
du -sh "$ROOT/ios/Python.xcframework"
echo "--- NodeMobile.xcframework ---"
du -sh "$ROOT/ios/NodeMobile.xcframework"
ls "$ROOT/ios/Python.xcframework" "$ROOT/ios/NodeMobile.xcframework"

cat > "$ROOT/build/reports/frameworks.txt" 2>/dev/null || { mkdir -p "$ROOT/build/reports"; cat > "$ROOT/build/reports/frameworks.txt"; }
{
  echo "Python support: beeware/Python-Apple-support 3.12-b14 (sha256 $PY_SHA)"
  echo "NodeMobile: fogtape/nodejs-mobile v24.22.1-0 LITE (sha256 $NODE_SHA)"
  echo
  echo "Python.xcframework slices:"
  for f in "$ROOT/ios/Python.xcframework"/ios-*/Python.framework/Python; do
    echo "  $f"
    xcrun vtool -show-build "$f" 2>/dev/null | grep -E "platform|minos|sdk" || true
    lipo -info "$f"
  done
  echo
  echo "NodeMobile.xcframework slices:"
  for f in "$ROOT/ios/NodeMobile.xcframework"/ios-*/NodeMobile.framework/NodeMobile; do
    echo "  $f"
    xcrun vtool -show-build "$f" 2>/dev/null | grep -E "platform|minos|sdk" || true
    lipo -info "$f"
  done
} > "$ROOT/build/reports/frameworks.txt"
cat "$ROOT/build/reports/frameworks.txt"
