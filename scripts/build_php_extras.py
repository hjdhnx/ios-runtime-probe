#!/usr/bin/env python3
"""Cross-compile the PHP extensions missing from the NativePHP iOS payload.

The prebuilt NativePHP/PHP 8.3.38 static libraries (ios/php) already contain
php's "core default" extensions (curl, openssl, mbstring, dom, sqlite3,
pdo_sqlite, zlib, sodium, iconv, ...). This script builds the remaining
useful extensions from the matching php-src tarball into
ios/php/Libraries/iphoneos/libphp_extras.a:

    mysqlnd, mysqli, pdo_mysql   (MySQL / MariaDB, including TLS + compression)
    zip                          (ZipArchive, against the bundled libzip)
    exif                         (exif_read_data, ...)
    calendar                     (cal_*, easter_*, ...)
    ftp                          (FTP + FTPS, against the bundled OpenSSL)
    soap                         (SoapClient / SoapServer, against libxml2)

All objects are compiled with the same ABI as libphp.a (ZTS=1,
ZEND_ENABLE_STATIC_TSRMLS_CACHE=1, ARM64 iphoneos, min iOS 15.0) so that
PhpBridge.c can register the module entries inside php_module_startup().

Usage:
  python3 scripts/build_php_extras.py build   # produce libphp_extras.a
  python3 scripts/build_php_extras.py verify  # check output archive
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "build" / "cache"
SRC_ROOT = ROOT / "build" / "php-extras-src"
OBJ_ROOT = ROOT / "build" / "php-extras-obj"
PHP_INCLUDE = ROOT / "ios" / "php" / "Include"
OUT_DIR = ROOT / "ios" / "php" / "Libraries" / "iphoneos"
OUT_A = OUT_DIR / "libphp_extras.a"

PHP_VERSION = "8.3.38"
PHP_URL = f"https://www.php.net/distributions/php-{PHP_VERSION}.tar.xz"
PHP_TAR = CACHE / f"php-{PHP_VERSION}.tar.xz"
PHP_SHA = "c66ae4a604629c44af9a702a60961053cbc989c3b1796c5d8f525a5a8f0ea415"

MIN_IOS = "15.0"

# Extension -> source files (relative to php-src-<ver>/).
EXTENSIONS: dict[str, list[str]] = {
    "mysqlnd": [
        "ext/mysqlnd/mysqlnd_connection.c",
        "ext/mysqlnd/mysqlnd_alloc.c",
        "ext/mysqlnd/mysqlnd_charset.c",
        "ext/mysqlnd/mysqlnd_wireprotocol.c",
        "ext/mysqlnd/mysqlnd_loaddata.c",
        "ext/mysqlnd/mysqlnd_reverse_api.c",
        "ext/mysqlnd/mysqlnd_vio.c",
        "ext/mysqlnd/mysqlnd_protocol_frame_codec.c",
        "ext/mysqlnd/mysqlnd_statistics.c",
        "ext/mysqlnd/mysqlnd_driver.c",
        "ext/mysqlnd/mysqlnd_ext_plugin.c",
        "ext/mysqlnd/mysqlnd_auth.c",
        "ext/mysqlnd/mysqlnd_result.c",
        "ext/mysqlnd/mysqlnd_result_meta.c",
        "ext/mysqlnd/mysqlnd_debug.c",
        "ext/mysqlnd/mysqlnd_commands.c",
        "ext/mysqlnd/mysqlnd_block_alloc.c",
        "ext/mysqlnd/mysqlnd_read_buffer.c",
        "ext/mysqlnd/mysqlnd_plugin.c",
        "ext/mysqlnd/mysqlnd_ps.c",
        "ext/mysqlnd/mysqlnd_ps_codec.c",
        "ext/mysqlnd/php_mysqlnd.c",
    ],
    "mysqli": [
        "ext/mysqli/mysqli.c",
        "ext/mysqli/mysqli_api.c",
        "ext/mysqli/mysqli_prop.c",
        "ext/mysqli/mysqli_nonapi.c",
        "ext/mysqli/mysqli_report.c",
        "ext/mysqli/mysqli_driver.c",
        "ext/mysqli/mysqli_warning.c",
        "ext/mysqli/mysqli_exception.c",
        "ext/mysqli/mysqli_result_iterator.c",
    ],
    "pdo_mysql": [
        "ext/pdo_mysql/pdo_mysql.c",
        "ext/pdo_mysql/mysql_driver.c",
        "ext/pdo_mysql/mysql_statement.c",
    ],
    "zip": [
        "ext/zip/php_zip.c",
        "ext/zip/zip_stream.c",
    ],
    "exif": ["ext/exif/exif.c"],
    "calendar": [
        "ext/calendar/calendar.c",
        "ext/calendar/dow.c",
        "ext/calendar/french.c",
        "ext/calendar/gregor.c",
        "ext/calendar/jewish.c",
        "ext/calendar/julian.c",
        "ext/calendar/easter.c",
        "ext/calendar/cal_unix.c",
    ],
    "ftp": ["ext/ftp/php_ftp.c", "ext/ftp/ftp.c"],
    "soap": [
        "ext/soap/soap.c",
        "ext/soap/php_encoding.c",
        "ext/soap/php_http.c",
        "ext/soap/php_packet_soap.c",
        "ext/soap/php_schema.c",
        "ext/soap/php_sdl.c",
        "ext/soap/php_xml.c",
    ],
}

# Feature defines that the PHP ./configure pass would add for these extensions.
DEFINES = [
    # ZTS ABI parity with libphp.a
    "ZEND_ENABLE_STATIC_TSRMLS_CACHE=1",
    # mysqlnd: TLS via php streams + OpenSSL RSA auth plugins + zlib protocol
    "MYSQLND_SSL_SUPPORTED=1",
    "MYSQLND_HAVE_SSL=1",
    "MYSQLND_COMPRESSION_ENABLED=1",
    "PDO_USE_MYSQLND=1",
    # zip (libzip 1.12.1 in ios/php/Libraries)
    "HAVE_ZIP=1",
    "HAVE_SET_MTIME=1",
    "HAVE_ENCRYPTION=1",
    "HAVE_LIBZIP_VERSION=1",
    "HAVE_PROGRESS_CALLBACK=1",
    "HAVE_CANCEL_CALLBACK=1",
    "HAVE_METHOD_SUPPORTED=1",
    # exif / calendar / ftp / soap
    "HAVE_EXIF=1",
    "HAVE_CALENDAR=1",
    "HAVE_FTP=1",
    "HAVE_FTP_SSL=1",
    "HAVE_SOAP=1",
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_php_source() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    if PHP_TAR.is_file() and sha256(PHP_TAR) == PHP_SHA:
        print(f"cached: {PHP_TAR.name}")
        return
    print(f"downloading: {PHP_URL}")
    tmp = PHP_TAR.with_suffix(".part")
    with urllib.request.urlopen(PHP_URL, timeout=180) as r, tmp.open("wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    actual = sha256(tmp)
    if actual != PHP_SHA:
        tmp.unlink(missing_ok=True)
        raise SystemExit(f"sha256 mismatch for {PHP_TAR.name}: got {actual}, expected {PHP_SHA}")
    tmp.replace(PHP_TAR)


def extract_php_source() -> Path:
    src = SRC_ROOT / f"php-{PHP_VERSION}"
    if (src / "ext" / "mysqli" / "mysqli.c").is_file():
        return src
    if SRC_ROOT.exists():
        shutil.rmtree(SRC_ROOT)
    SRC_ROOT.mkdir(parents=True)
    print(f"extracting PHP {PHP_VERSION} source...")
    subprocess.run(["tar", "-xJf", str(PHP_TAR), "-C", str(SRC_ROOT)], check=True)
    if not src.is_dir():
        raise SystemExit(f"unexpected PHP source layout under {SRC_ROOT}")
    return src


def xcrun(*args: str) -> str:
    out = subprocess.run(["xcrun", *args], check=True, capture_output=True, text=True)
    return out.stdout.strip()


def include_dirs(src: Path) -> list[str]:
    """Header search paths mirroring NativePHP's HEADER_SEARCH_PATHS=Include/**."""
    dirs: list[str] = []

    def add_tree(base: Path) -> None:
        if not base.is_dir():
            return
        dirs.append(str(base))
        for root, subdirs, _files in os.walk(base):
            # Skip unrelated doc/test dirs and prebuilt script folders.
            subdirs[:] = sorted(d for d in subdirs if d not in ("tests", "test", "libmagic"))
            for d in subdirs:
                dirs.append(os.path.join(root, d))

    add_tree(PHP_INCLUDE / "php")
    add_tree(PHP_INCLUDE / "libxml2")
    # php-src root so `ext/mysqlnd/...` style includes resolve.
    dirs.append(str(src))
    # ext/pcre so `#include "pcre2lib/pcre2.h"` (HAVE_BUNDLED_PCRE) resolves.
    add_tree(src / "ext" / "pcre")
    add_tree(src / "ext" / "mysqlnd")
    add_tree(src / "ext" / "mysqli")
    add_tree(src / "ext" / "pdo_mysql")
    add_tree(src / "ext" / "zip")
    add_tree(src / "ext" / "exif")
    add_tree(src / "ext" / "calendar")
    add_tree(src / "ext" / "ftp")
    add_tree(src / "ext" / "soap")
    # Third-party headers bundled by the NativePHP payload.
    for sub in ("", "openssl", "zlib", "zip", "curl", "iconv", "sqlite", "libxml2"):
        p = PHP_INCLUDE / sub if sub else PHP_INCLUDE
        if p.is_dir() and str(p) not in dirs:
            dirs.append(str(p))
    return dirs


def build() -> None:
    if not (PHP_INCLUDE / "php" / "main" / "php.h").is_file():
        raise SystemExit("ios/php/Include missing; run scripts/fetch_runtimes.sh first")
    if not (PHP_INCLUDE / "zip" / "zip.h").is_file():
        raise SystemExit("ios/php/Include/zip missing; run scripts/fetch_runtimes.sh first")

    download_php_source()
    src = extract_php_source()

    sdk = xcrun("--sdk", "iphoneos", "--show-sdk-path")
    cc = xcrun("--sdk", "iphoneos", "--find", "clang")
    libtool = "/usr/bin/libtool"

    if OBJ_ROOT.exists():
        shutil.rmtree(OBJ_ROOT)
    OBJ_ROOT.mkdir(parents=True)

    incflags: list[str] = []
    for d in include_dirs(src):
        incflags += ["-I", d]

    cflags = [
        "-arch", "arm64",
        "-isysroot", sdk,
        "-mios-version-min=" + MIN_IOS,
        "-O2",
        "-fPIC",
        "-Wno-deprecated-declarations",
        "-Wno-unused-function",
        "-Wno-unused-variable",
        "-Wno-incompatible-pointer-types",
    ]
    for d in DEFINES:
        cflags.append("-D" + d)

    objects: list[str] = []
    failures: list[str] = []

    for ext, files in EXTENSIONS.items():
        ext_obj_dir = OBJ_ROOT / ext
        ext_obj_dir.mkdir(parents=True)
        for rel in files:
            source = src / rel
            if not source.is_file():
                raise SystemExit(f"missing source: {source}")
            obj = ext_obj_dir / (source.stem + ".o")
            cmd = [cc, "-c", str(source), "-o", str(obj), *cflags, *incflags]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                failures.append(f"=== {rel} ===\n{res.stderr[-4000:]}")
                print(f"FAIL {rel}")
            else:
                objects.append(str(obj))
                print(f"  ok {rel}")
        if failures:
            print("\n".join(failures))
            raise SystemExit(f"compile failed in {ext} ({len(failures)} file(s))")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if OUT_A.exists():
        OUT_A.unlink()
    subprocess.run(
        [libtool, "-static", "-o", str(OUT_A), *objects],
        check=True,
    )

    # Sanity: the archive must be arm64 device code and expose all module entries.
    lipo = subprocess.run(["lipo", "-info", str(OUT_A)], capture_output=True, text=True)
    print(lipo.stdout.strip())
    if "arm64" not in lipo.stdout:
        raise SystemExit("libphp_extras.a is not arm64")
    print(f"built: {OUT_A} ({OUT_A.stat().st_size} bytes)")


def verify() -> None:
    if not OUT_A.is_file():
        raise SystemExit(f"missing {OUT_A}; run `build` first")
    names = subprocess.run(["nm", "-g", str(OUT_A)], capture_output=True, text=True, check=True).stdout
    expected = [
        "_mysqlnd_module_entry",
        "_mysqli_module_entry",
        "_pdo_mysql_module_entry",
        "_zip_module_entry",
        "_exif_module_entry",
        "_calendar_module_entry",
        "_php_ftp_module_entry",
        "_soap_module_entry",
    ]
    missing = [n for n in expected if n not in names]
    if missing:
        raise SystemExit(f"libphp_extras.a missing module entries: {missing}")
    print(f"libphp_extras.a verified: {len(expected)} module entries present")


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in ("build", "verify"):
        print(__doc__)
        return 2
    if sys.argv[1] == "build":
        build()
    else:
        verify()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
