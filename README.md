# iOS Runtime Probe

Minimal Flutter iOS probe app that proves three embedded runtimes work on a real
iPhone:

- **Node.js 24** (`fogtape/nodejs-mobile` `v24.22.1-0`, **lite flavor**, iOS arm64).
  Lite omits Inspector, SQLite/Web Storage, TypeScript type-stripping and SEA
  (not used by this probe or by DsPlayer's Node services).
- **CPython 3.12** (`beeware/Python-Apple-support` `3.12-b14`, arm64 device +
  simulator slices) with these pinned third-party packages importable and
  functional: `requests`, `lxml`, `pycryptodome`, `pyquery`,
  `beautifulsoup4`, `jsonpath==0.82.2` (local wheel),
  `json5`, `jinja2`, `cachetools`, plus their required transitive deps.
- **PHP 8.3.38** (`NativePHP/php-bin-mobile` release 4.2.2, iOS arm64 static
  libraries + headers, embed SAPI) with `json`, `pcre`, `mbstring`, `openssl`,
  `curl`, `zlib`, `dom`, `simplexml`, `xmlreader`/`xmlwriter`, `sqlite3`,
  `pdo_sqlite`, `sodium`, `iconv`, `hash`, `filter`, `session`, `ctype`,
  `tokenizer`, `fileinfo`, `posix`, `sockets`, `bcmath` compiled in, plus
  `mysqlnd`, `mysqli`, `pdo_mysql`, `zip`, `exif`, `calendar`, `ftp`, `soap`
  cross-compiled from the matching PHP 8.3.38 source into `libphp_extras.a`
  (`scripts/build_php_extras.py`) and registered as built-in modules. All of
  them are enabled by default in the generated `php.ini` (MySQL, SQLite,
  zip, exif, calendar, ftp, soap, opcache).

The app is a single screen with a **运行 Python** button, a **运行 Node.js**
button, a **运行 PHP** button and a scrollable log area. Each button runs a
self-contained probe script (`ios/Runner/probe.py` / `probe.js` / `probe.php`)
inside the embedded runtime and prints the full probe transcript (`OK`/`FAIL`
per check and a final `PROBE_*_RESULT: PASS|FAIL` marker). PHP runs on its own
dedicated pthread via `php_embed_init` (`ios/Runner/PhpBridge.c`); output is
captured through the SAPI `ub_write` callback and written to the sandbox.

## How it is built

Every build happens on GitHub Actions `macos-26` runners — no local Mac is
required. `.github/workflows/build-ios.yml`:

1. Pins Flutter 3.47.2 (`subosito/flutter-action`) and runs `flutter analyze`.
2. `scripts/fetch_runtimes.sh` downloads and SHA256-verifies the Node.js and
   Python XCFrameworks plus the NativePHP PHP 8.3.38 static-library payload
   (`ios/php/{Include,Libraries}`) and prints architecture evidence.
3. `scripts/ios_libs_build.sh` cross-compiles static `libiconv`, `libxml2`
   (2.14.6) and `libxslt` (1.1.43) for arm64 iphoneos using the stub
   compilers shipped inside `Python.xcframework`.
4. `scripts/build_python_runtime.py prepare|venv|build-wheels` downloads the
   pinned pure-Python wheels / source sdists and builds the native extension
   wheels (`MarkupSafe`, `lxml`, `pycryptodome`) in an iOS cross virtualenv.
5. `flutter build ios --release --no-codesign` builds the app.
6. `scripts/build_python_runtime.py assemble|verify` copies the stdlib and
   installed packages into `Runner.app/python/lib/python3.12`, converts every
   extension `.so` into `Frameworks/<module>.framework` + `.fwork` marker as
   required by iOS, and checks the result.
   Assemble also prunes Python development payloads (`test`, `idlelib`,
   `ensurepip`, `tkinter`, `lib2to3`, `pydoc_data`, `turtledemo`,
   `Crypto/SelfTest`, lxml sources/headers, CPython test extensions) and runs
   `strip -x` on every embedded framework binary to trim local symbols.
7. `scripts/package_ipa.sh` zips `Payload/Runner.app` into
   `dist/IosRuntimeProbe-1.2.0-unsigned.ipa`.

PHP is linked statically (no embedded framework): the Xcode target links
`libphp.a`, `libphp_extras.a` (MySQL/zip/exif/calendar/ftp/soap) and the
bundled dependency archives (`libcurl`, `libssl`/`libcrypto`,
`libsodium`, `libonig`, `libsqlite3`, `libzip`, `libxml2`, `libz`, `libiconv`,
`libcharset`), plus `PhpBridge.c`, which supplies empty stubs for the `nativephp`
extension's host callbacks (`NativePHPCall`/`NativePHPCan`/`NativeElement_*`/
`NativeUI_*`) that `libphp.a` references but the probe never calls, and hooks
`php_register_internal_extensions_func` to add the extra module entries.

Pushing a `v*` tag also creates a GitHub Release with the unsigned IPA and
the build evidence reports (`build-evidence.txt`, `arch-checks.txt`,
`frameworks.txt`).

## Outputs

On a successful run, the workflow uploads an artifact
`ios-runtime-probe-unsigned-ipa` and (on tag builds) a Release containing:

- `IosRuntimeProbe-1.2.0-unsigned.ipa` — **unsigned**; self-sign it (e.g.
  Sideloadly) to install on an iPhone.
- `build-evidence.txt` — toolchain versions, framework architecture info,
  SHA256 hashes.
- `arch-checks.txt` — `lipo`/`otool` evidence that the embedded framework
  binaries are iOS arm64.
- `frameworks.txt` — slice/minimum-OS info for the XCFrameworks and PHP static libraries.

## Pinned versions

See `app/runtime-lock/python-requirements.lock`, `app/runtime-lock/node-runtime.json`
and `app/runtime-lock/php-runtime.json`. The local `jsonpath` wheel lives at
`app/wheels/jsonpath-0.82.2-py3-none-any.whl` and is verified by
`scripts/verify_jsonpath_wheel.py` (SHA256, metadata, internal path, import
name and a sample expression).

## 文档

- [docs/PROJECT-HISTORY.md](docs/PROJECT-HISTORY.md) — 需求、关键决策、CI 演进时间线、踩坑清单、版本记录
- [docs/IOS-RUNTIME-INTEGRATION.md](docs/IOS-RUNTIME-INTEGRATION.md) — 构建管线原理（XCFramework、`.fwork`、交叉 venv、静态库、体积优化）
- [docs/ADD-NEW-RUNTIME.md](docs/ADD-NEW-RUNTIME.md) — 新增 PHP 等原生运行时的适配清单

## Pinned versions

See `app/runtime-lock/python-requirements.lock` and
`app/runtime-lock/node-runtime.json`. The local `jsonpath` wheel lives at
`app/wheels/jsonpath-0.82.2-py3-none-any.whl` and is verified by
`scripts/verify_jsonpath_wheel.py` (SHA256, metadata, internal path, import
name and a sample expression).
