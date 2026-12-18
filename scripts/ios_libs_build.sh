#!/bin/bash
# Build static libiconv / libxml2 / libxslt for arm64 iphoneos.
# Outputs: build/ios-libs/prefix/{include,lib/*.a}
#
# Requires an iOS cross toolchain (xcrun + iPhoneOS SDK) and the Python
# framework slice bin/ stubs for CC/AR.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC_DIR="$ROOT/build/ios-libs/src"
PREFIX="$ROOT/build/ios-libs/prefix"
SLICE="$ROOT/ios/Python.xcframework/ios-arm64"
PATCH_DIR="$ROOT/scripts/ios-libs/patches"

export IPHONEOS_DEPLOYMENT_TARGET="${IPHONEOS_DEPLOYMENT_TARGET:-15.0}"
unset IOS_SDK_VERSION || true

CC="$SLICE/bin/arm64-apple-ios-clang"
CXX="$SLICE/bin/arm64-apple-ios-clang++"
AR="$SLICE/bin/arm64-apple-ios-ar"
RANLIB="$(xcrun --sdk iphoneos --find ranlib)"
STRIP="$(xcrun --sdk iphoneos --find strip)"

export CC CXX AR RANLIB STRIP
export CFLAGS="-O2 -isysroot $(xcrun --sdk iphoneos --show-sdk-path) -mios-version-min=$IPHONEOS_DEPLOYMENT_TARGET"
export CPPFLAGS="$CFLAGS"
export LDFLAGS="$CFLAGS"

mkdir -p "$SRC_DIR" "$PREFIX"

fetch_tgz() {
  local url="$1" out="$2" sha="$3"
  if [ -f "$out" ] && echo "$sha  $out" | shasum -a 256 -c - >/dev/null 2>&1; then
    return
  fi
  echo "downloading $url"
  curl -fL --retry 5 --retry-delay 3 -o "$out" "$url"
  echo "$sha  $out" | shasum -a 256 -c -
}

LIBICONV_TGZ="$ROOT/build/cache/libiconv-1.19.tar.gz"
LIBXML2_TGZ="$ROOT/build/cache/libxml2-2.14.6.tar.xz"
LIBXSLT_TGZ="$ROOT/build/cache/libxslt-1.1.43.tar.xz"

fetch_tgz "https://ftp.gnu.org/pub/gnu/libiconv/libiconv-1.19.tar.gz" "$LIBICONV_TGZ" \
  "88dd96a8c0464eca144fc791ae60cd31cd8ee78321e67397e25fc095c4a19aa6"
fetch_tgz "https://download.gnome.org/sources/libxml2/2.14/libxml2-2.14.6.tar.xz" "$LIBXML2_TGZ" \
  "7ce458a0affeb83f0b55f1f4f9e0e55735dbfc1a9de124ee86fb4a66b597203a"
fetch_tgz "https://download.gnome.org/sources/libxslt/1.1.43/libxslt-1.1.43.tar.xz" "$LIBXSLT_TGZ" \
  "5a3d6b383ca5afc235b171118e90f5ff6aa27e9fea3303065231a6d403f0183a"

rm -rf "$SRC_DIR"/*
tar -xzf "$LIBICONV_TGZ" -C "$SRC_DIR"
tar -xJf "$LIBXML2_TGZ" -C "$SRC_DIR"
tar -xJf "$LIBXSLT_TGZ" -C "$SRC_DIR"

JOBS="$(sysctl -n hw.ncpu 2>/dev/null || echo 4)"

echo "=== libiconv ==="
cd "$SRC_DIR/libiconv-1.19"
./configure \
  --host=aarch64-apple-ios \
  --prefix="$PREFIX" \
  --disable-shared --enable-static \
  --disable-dependency-tracking \
  --disable-nls \
  --disable-tools \
  CC="$CC" CXX="$CXX" AR="$AR" RANLIB="$RANLIB" \
  CFLAGS="$CFLAGS" LDFLAGS="$LDFLAGS"
make -j"$JOBS"
make install

echo "=== libxml2 ==="
cd "$SRC_DIR/libxml2-2.14.6"
python3 -c "import sys; sys.path.insert(0, '$ROOT/scripts/ios-libs'); from patch_lxml_deplibs import apply_patch_file; apply_patch_file('$PATCH_DIR/libxml2-2.14.6-backport1.patch', root='.')" 
./configure \
  --host=aarch64-apple-ios \
  --prefix="$PREFIX" \
  --disable-shared --enable-static \
  --disable-dependency-tracking \
  --without-python --without-lzma \
  --with-iconv="$PREFIX" \
  --without-http --without-ftp \
  CC="$CC" CXX="$CXX" AR="$AR" RANLIB="$RANLIB" \
  CFLAGS="$CFLAGS" LDFLAGS="$LDFLAGS"
make -j"$JOBS"
make install

echo "=== libxslt ==="
cd "$SRC_DIR/libxslt-1.1.43"
python3 -c "import sys; sys.path.insert(0, '$ROOT/scripts/ios-libs'); from patch_lxml_deplibs import apply_patch_file; apply_patch_file('$PATCH_DIR/libxslt-1.1.43-backport1.patch', root='.')" 
./configure \
  --host=aarch64-apple-ios \
  --prefix="$PREFIX" \
  --disable-shared --enable-static \
  --disable-dependency-tracking \
  --without-python --without-crypto \
  --with-libxml-prefix="$PREFIX" \
  CC="$CC" CXX="$CXX" AR="$AR" RANLIB="$RANLIB" \
  CFLAGS="$CFLAGS" LDFLAGS="$LDFLAGS"
make -j"$JOBS"
make install

echo "=== built static libraries ==="
ls -la "$PREFIX/lib"
for a in "$PREFIX/lib"/*.a; do
  echo "$a"
  xcrun lipo -info "$a" || true
done
