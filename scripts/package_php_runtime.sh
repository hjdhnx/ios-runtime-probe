#!/bin/bash
# Package the compiled PHP 8.3.38 iOS runtime (headers + static libs, including
# libphp_extras.a with mysqlnd/mysqli/pdo_mysql/zip/exif/calendar/ftp/soap)
# into a single tarball under dist/ for reuse by other iOS projects
# (e.g. DsPlayerOpen).
#
# Usage: bash scripts/package_php_runtime.sh
# Outputs:
#   dist/IosPhpRuntime-8.3.38-arm64.tar.gz
#   dist/IosPhpRuntime-8.3.38-arm64.tar.gz.sha256
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PHP_DIR="$ROOT/ios/php"
INC="$PHP_DIR/Include"
LIBS="$PHP_DIR/Libraries/iphoneos"
OUT_DIR="$ROOT/dist"
NAME="IosPhpRuntime-8.3.38-arm64"
OUT="$OUT_DIR/$NAME.tar.gz"
PHP_VERSION="8.3.38"

for need in "$INC/php/main/php.h" "$LIBS/libphp.a" "$LIBS/libphp_extras.a"; do
  if [ ! -f "$need" ]; then
    echo "error: missing $need (run fetch_runtimes.sh + build_php_extras.py first)" >&2
    exit 1
  fi
done

mkdir -p "$OUT_DIR"
rm -f "$OUT"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

STAGE="$WORK/$NAME"
mkdir -p "$STAGE/php"
cp -R "$INC" "$STAGE/php/Include"
mkdir -p "$STAGE/php/Libraries/iphoneos"
cp "$LIBS"/*.a "$STAGE/php/Libraries/iphoneos/"

# Human-readable notice shipped inside the archive.
cat > "$STAGE/README.txt" <<'EOF'
iOS PHP 8.3.38 runtime payload (arm64 device)

Layout:
  php/Include/                 PHP headers (php_embed SAPI)
  php/Libraries/iphoneos/      static libraries:
    libphp.a                   PHP 8.3.38 (NativePHP/php-bin-mobile 4.2.2)
    libphp_extras.a            mysqlnd, mysqli, pdo_mysql, zip, exif,
                               calendar, ftp, soap (built from php-8.3.38 source)
    libcurl libssl libcrypto libsodium libonig libsqlite3 libzip libxml2 libz
    libiconv libcharset
  MANIFEST.sha256              checksums for every file in this archive

Integration docs / source:
  https://github.com/hjdhnx/ios-runtime-probe
  docs/DSPLAYER-PORTING.md, docs/IOS-RUNTIME-INTEGRATION.md
  bridge source: ios/Runner/PhpBridge.c + ios/Runner/PhpBridge.h

Build ABI: arm64 iphoneos, min iOS 15.0, PHP ZTS=1 (php_embed_init must run
and be called on a single dedicated pthread). All extensions are compiled in
as built-in modules; see docs for php.ini defaults and linker flags.

License:
  PHP License 3.01 (PHP); OpenSSL Apache-2.0; curl MIT; SQLite public domain;
  libxml2 MIT; oniguruma BSD; sodium ISC; zlib; libzip BSD; libiconv LGPL;
  NativePHP php-bin-mobile payload MIT.
EOF

# Per-file checksums (paths relative to stage root). Avoid sort -z (not
# available on macOS BSD sort) and shasum globbing; payload paths are ASCII.
(
  cd "$STAGE"
  find . -type f ! -name MANIFEST.sha256 | LC_ALL=C sort | while IFS= read -r rel; do
    shasum -a 256 "$rel"
  done > MANIFEST.sha256
)

# Deterministic-ish tar without macOS extended attributes / ._ files.
COPYFILE_DISABLE=1 tar -czf "$OUT" -C "$WORK" "$NAME"
shasum -a 256 "$OUT" > "$OUT.sha256"

echo "PHP payload: $OUT ($(stat -f%z "$OUT" 2>/dev/null || stat -c%s "$OUT") bytes)"
cat "$OUT.sha256"
echo "contents:"
if command -v tar >/dev/null 2>&1; then
  tar -tzf "$OUT" | head -20
fi
