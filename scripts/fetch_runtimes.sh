#!/bin/bash
# Fetch and verify the pinned Node.js 24 (nodejs-mobile), CPython 3.12
# (Python-Apple-support) and PHP 8.3.38 (NativePHP/php-bin-mobile) iOS
# runtimes into ios/. PHP is a static-library payload (Include/ + Libraries/)
# rather than an XCFramework.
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

# NativePHP/php-bin-mobile release 4.2.2 (PHP 8.3.38), iOS arm64 device slice.
# Manifest: https://bin.nativephp.com/main/4.2.2.json
PHP_URL="https://bin.nativephp.com/main/8.3/ios/ios-4.2.2-php8.3.38.zip"
PHP_SHA="e56efde59cf81d78f115d89eceabb29eb54ee984793a0890acc04efb2a0f89d1"
PHP_ZIP="$CACHE/nativephp-ios-php8.3.38.zip"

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
fetch "$PHP_URL" "$PHP_ZIP" "$PHP_SHA"

rm -rf "$ROOT/build/python_support" "$ROOT/build/node_support" "$ROOT/build/php_support"
mkdir -p "$ROOT/build/python_support" "$ROOT/build/node_support" "$ROOT/build/php_support"

tar -xzf "$PY_TAR" -C "$ROOT/build/python_support"
unzip -q "$NODE_ZIP" -d "$ROOT/build/node_support"
unzip -q "$PHP_ZIP" -d "$ROOT/build/php_support"

rm -rf "$ROOT/ios/Python.xcframework" "$ROOT/ios/NodeMobile.xcframework" "$ROOT/ios/php"
mv "$ROOT/build/python_support/Python.xcframework" "$ROOT/ios/Python.xcframework"
mv "$ROOT/build/node_support/NodeMobile.xcframework" "$ROOT/ios/NodeMobile.xcframework"
# PHP payload is Include/ (headers) + Libraries/ (static .a). The Xcode project
# expects them directly under ios/php/{Include,Libraries}.
mkdir -p "$ROOT/ios/php"
mv "$ROOT/build/php_support/Include" "$ROOT/ios/php/Include"
mv "$ROOT/build/php_support/Libraries" "$ROOT/ios/php/Libraries"

echo "--- Python.xcframework ---"
du -sh "$ROOT/ios/Python.xcframework"
echo "--- NodeMobile.xcframework ---"
du -sh "$ROOT/ios/NodeMobile.xcframework"
echo "--- php (static libs + headers) ---"
du -sh "$ROOT/ios/php/Include" "$ROOT/ios/php/Libraries/iphoneos"
ls "$ROOT/ios/Python.xcframework" "$ROOT/ios/NodeMobile.xcframework" "$ROOT/ios/php"

cat > "$ROOT/build/reports/frameworks.txt" 2>/dev/null || { mkdir -p "$ROOT/build/reports"; cat > "$ROOT/build/reports/frameworks.txt"; }
{
  echo "Python support: beeware/Python-Apple-support 3.12-b14 (sha256 $PY_SHA)"
  echo "NodeMobile: fogtape/nodejs-mobile v24.22.1-0 LITE (sha256 $NODE_SHA)"
  echo "PHP: NativePHP/php-bin-mobile 4.2.2 PHP 8.3.38 ios-arm64 (sha256 $PHP_SHA)"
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
  echo
  echo "PHP apple static libraries:"
  for f in "$ROOT/ios/php/Libraries/iphoneos"/*.a; do
    echo "  $f ($(du -h "$f" | cut -f1))"
    lipo -info "$f"
  done
} > "$ROOT/build/reports/frameworks.txt"
cat "$ROOT/build/reports/frameworks.txt"
