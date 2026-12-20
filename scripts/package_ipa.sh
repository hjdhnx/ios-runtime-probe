#!/bin/bash
# Package an unsigned Flutter iOS build (build/ios/iphoneos/Runner.app) into an
# unsigned IPA under dist/ and emit build reports.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="${1:-$ROOT/build/ios/iphoneos/Runner.app}"
VERSION="$(grep -E '^version:' "$ROOT/pubspec.yaml" | sed -E 's/^version:[[:space:]]*([^+]+).*/\1/')"
OUT_DIR="$ROOT/dist"
OUT="$OUT_DIR/IosRuntimeProbe-${VERSION}-unsigned.ipa"

if [ ! -d "$APP" ]; then
  echo "error: app bundle not found: $APP" >&2
  exit 1
fi

mkdir -p "$OUT_DIR" "$ROOT/build/reports"
rm -f "$OUT"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/Payload"
cp -R "$APP" "$WORK/Payload/Runner.app"
(cd "$WORK" && zip -qry -9 "$OUT" Payload)
echo "IPA: $OUT ($(stat -f%z "$OUT" 2>/dev/null || stat -c%s "$OUT") bytes)"
shasum -a 256 "$OUT" | tee "$ROOT/build/reports/ipa.sha256"

echo "=== Runner.app frameworks ==="
ls -1 "$APP/Frameworks" > "$ROOT/build/reports/frameworks-list.txt"
cat "$ROOT/build/reports/frameworks-list.txt"
echo "=== architecture checks ==="
{
  echo "IPA: $OUT"
  echo "SHA256: $(shasum -a 256 "$OUT" | awk '{print $1}')"
  echo
  for fw in "$APP/Frameworks/Python.framework/Python" \
            "$APP/Frameworks/NodeMobile.framework/NodeMobile" \
            "$APP/Frameworks/lxml.etree.framework/lxml.etree" \
            "$APP/Frameworks/Crypto.Cipher._raw_aes.framework/Crypto.Cipher._raw_aes" \
            "$APP/Frameworks/markupsafe._speedups.framework/markupsafe._speedups" \
            "$APP/Runner" "$APP/probe.php"; do
    if [ -f "$fw" ]; then
      echo "$fw"
      if file "$fw" | grep -q Mach-O; then
        lipo -info "$fw"
        otool -L "$fw" | head -5
      else
        echo "  (non-Mach-O resource, $(stat -f%z "$fw" 2>/dev/null || stat -c%s "$fw") bytes)"
      fi
    else
      echo "MISSING: $fw"
    fi
  done
} > "$ROOT/build/reports/arch-checks.txt"
cat "$ROOT/build/reports/arch-checks.txt"
