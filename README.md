# iOS Runtime Probe

Minimal Flutter iOS probe app that proves two embedded runtimes work on a real
iPhone:

- **Node.js 24** (`fogtape/nodejs-mobile` `v24.22.1-0`, **lite flavor**, iOS arm64).
  Lite omits Inspector, SQLite/Web Storage, TypeScript type-stripping and SEA
  (not used by this probe or by DsPlayer's Node services).
- **CPython 3.12** (`beeware/Python-Apple-support` `3.12-b14`, arm64 device +
  simulator slices) with these pinned third-party packages importable and
  functional: `requests`, `lxml`, `pycryptodome`, `pyquery`,
  `beautifulsoup4`, `jsonpath==0.82.2` (local wheel),
  `json5`, `jinja2`, `cachetools`, plus their required transitive deps.

The app is a single screen with a **运行 Python** button, a **运行 Node.js**
button, and a scrollable log area. Each button runs a self-contained probe
script (`ios/Runner/probe.py` / `ios/Runner/probe.js`) inside the embedded
runtime and prints the full probe transcript (`OK`/`FAIL` per check and a
final `PROBE_*_RESULT: PASS|FAIL` marker).

## How it is built

Every build happens on GitHub Actions `macos-26` runners — no local Mac is
required. `.github/workflows/build-ios.yml`:

1. Pins Flutter 3.47.2 (`subosito/flutter-action`) and runs `flutter analyze`.
2. `scripts/fetch_runtimes.sh` downloads and SHA256-verifies both
   XCFrameworks and prints slice/architecture evidence.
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
   `dist/IosRuntimeProbe-1.0.1-unsigned.ipa`.

Pushing a `v*` tag also creates a GitHub Release with the unsigned IPA and
the build evidence reports (`build-evidence.txt`, `arch-checks.txt`,
`frameworks.txt`).

## Outputs

On a successful run, the workflow uploads an artifact
`ios-runtime-probe-unsigned-ipa` and (on tag builds) a Release containing:

- `IosRuntimeProbe-1.0.1-unsigned.ipa` — **unsigned**; self-sign it (e.g.
  Sideloadly) to install on an iPhone.
- `build-evidence.txt` — toolchain versions, framework architecture info,
  SHA256 hashes.
- `arch-checks.txt` — `lipo`/`otool` evidence that the embedded framework
  binaries are iOS arm64.
- `frameworks.txt` — slice/minimum-OS info for the two XCFrameworks.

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
