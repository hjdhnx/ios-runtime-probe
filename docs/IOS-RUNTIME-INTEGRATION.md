# iOS 原生运行时集成原理与构建管线

这份文档讲清楚「为什么这么编、每一步在干嘛」，以便复用给其它运行时（PHP、ruby、Lua 等）。

## 1. 整体架构

```
Flutter UI (lib/main.dart)
   |  MethodChannel "ios_runtime_probe/runtime": runPython / runNode
   v
ios/Runner/AppDelegate.swift  (注册通道，后台队列执行，主线程回结果)
   v
ios/Runner/RuntimeBridge.mm   (ObjC++: runNodeProbe / runPythonProbe)
   +-- NodeMobile.xcframework  -> node_start(argc, argv)
   +-- Python.xcframework      -> Py_InitializeFromConfig / PyRun_StringFlags
   v
沙盒 Documents/<name>-probe.out  (stdout 重定向捕获，返回给 Dart)
```

- `ios/Runner/probe.js` / `probe.py` 是随 bundle 的探针脚本，通过
  `[[NSBundle mainBundle] pathForResource:ofType:]` 定位。
- 探针结果以 `PROBE_NODE_RESULT: PASS` / `PROBE_PYTHON_RESULT: PASS` 哨兵字符串判定，
  native 返回 `{ok, output}` 给 Dart。
- Python 的 `sys.stdout/stderr` 在 iOS 上默认写系统日志，所以用 Python 代码把 `sys.stdout`
  重定向到沙盒文件（再读回来）；Node 则用 fd 重定向（`freopen` + `dup2`）。

## 2. XCFramework 来源与校验

| 运行时 | 来源 | SHA256（zip/tar.gz） | 解压产物 |
|---|---|---|---|
| NodeMobile | `fogtape/nodejs-mobile` Release `v24.22.1-0` 的 `nodejs-mobile-ios-lite-24.22.1-0.zip` | `d973f3c6b836834d3a6dbd6b0462aaebf7bb7e914661f38ff937bf1f84fc35ad` | `NodeMobile.xcframework`（`ios-arm64` + `ios-arm64-simulator`，`NodeMobile.framework`，头文件只有 `int node_start(int argc, char *argv[])`） |
| Python | `beeware/Python-Apple-support` Release `3.12-b14` 的 `Python-3.12-iOS-support.b14.tar.gz` | `60eea051ebccdca4fd87121ac61e901fcb1fdfca4220b74f8b743e57afe82d8c` | `Python.xcframework`（`ios-arm64` + `ios-arm64_x86_64-simulator`） + `VERSIONS` + `testbed/` |

`scripts/fetch_runtimes.sh` 做下载、sha 校验、解压、放到 `ios/`（**不入 git**，CI 现场拉），
并写 `build/reports/frameworks.txt`（`xcrun vtool -show-build` + `lipo -info` 证据）。

Python XCFramework 关键目录（`ios-arm64` 切片）：

```
Python.framework/            # 动态库本体（Py_InitializeFromConfig 等）
  Headers/                   # C API 头（Python.h、cpython/*.h）
  Python
bin/                         # 交叉编译桩脚本（arm64-apple-ios-clang 等）
include/python3.12/          # 编译扩展用头文件
lib-arm64/python3.12/        # lib-dynload (66 个 .so) + _sysconfigdata__ios_arm64-iphoneos.py
platform-config/arm64-iphoneos/
  make_cross_venv.py         # 把 macOS venv 改造成交叉 venv
  _sysconfigdata... / _cross_*.py / sitecustomize.py
```

共享标准库（纯 py）在 `Python.xcframework/lib/python3.12/`（约 46MB，含 `encodings`）。

## 3. Python 依赖构建（scripts/build_python_runtime.py）

四个子命令：

### `prepare`
按 `app/runtime-lock/python-requirements.lock` 下载：
- 13 个纯 Python wheel（requests/urllib3/certifi/idna/charset-normalizer/pyquery/cssselect/
  soupsieve/beautifulsoup4/json5/jinja2/cachetools/typing-extensions）
- 3 个原生包 sdist（markupsafe-3.0.4、lxml-6.2.1、pycryptodome-4.8.0）
每个都做 SHA256 校验；`jsonpath` 用仓库内 `app/wheels/jsonpath-0.82.2-py3-none-any.whl`。

### `venv`
1. `python3 -m venv build/cross-venv`（CI 用 Python 3.12 宿主，`actions/setup-python@v5`）
2. 升级 pip/setuptools/wheel
3. 跑 `ios/Python.xcframework/ios-arm64/platform-config/arm64-iphoneos/make_cross_venv.py <venv>`：
   给 venv 塞入 `_cross_venv.py` / `_cross_arm64_iphoneos.py` / `_cross_venv.pth` 和
   sysconfigdata，使解释器报 `sys.platform == 'ios'`、`sysconfig.get_platform()` 返回
   `ios-13.0-arm64-iphoneos`。

### `build-wheels`
交叉环境（`cross_env()`）PATH 顺序：`Python.xcframework/ios-arm64/bin`（stub 编译器）→
cross-venv/bin → `/usr/bin` 等；设 `IPHONEOS_DEPLOYMENT_TARGET=15.0`；`unset DYLD_LIBRARY_PATH`。

- **MarkupSafe**：`pip wheel --no-build-isolation --no-deps`，出
  `markupsafe-3.0.4-cp312-cp312-ios_13_0_arm64_iphoneos.whl`（`markupsafe/_speedups.c`）
- **lxml**：`setup.py bdist_wheel --static --without-cython --with-xml2-config=… --with-xslt-config=…`，
  环境变量 `LXML_STATIC_INCLUDE_DIRS`/`LXML_STATIC_LIBRARY_DIRS`/`LXML_STATIC_CFLAGS`/
  `LXML_STATIC_BINARIES` 指向 `build/ios-libs/prefix`（见 §4）。产物含 `lxml/etree`、
  `lxml/objectify` 等 7 个扩展 `.so`
- **pycryptodome**：`pip wheel --no-build-isolation`，`PYCRYPTODOME_NO_SELFTEST=1`；
  **先给 `lib/Crypto/Util/_raw_api.py` 打 `.fwork` 回退补丁**（下文 §6）

每个产出 wheel 都解包，对其中每个 `.so` 用 `file` 检查必须含 `Mach-O` 且 `arm64`。

### `assemble` / `verify`
1. 清空 `Runner.app/python`，拷入共享标准库 + 切片 `lib-arm64` + 建立 `site-packages`
2. **裁剪**（见 §7）：删 stdlib 开发/测试目录、SelfTest、lxml 源码头文件、14 个 `_test*`
   扩展；**必须在 `.so` 帧化之前删**（lib-dynload 里的 `_test*.so` 删掉后不会生成 framework）
3. 解压 13 个纯 wheel + 3 个原生 wheel 到 `site-packages`
4. 把所有 `.so` 转成 `Frameworks/<module>.framework/<module>` + 原位置 `.fwork` + `.origin`
5. `strip -x` 所有非 Flutter/App 的 framework 二进制
6. `verify` 断言 `site.py`、`encodings`、各第三方包 `__init__.py`、`probe.py`/`probe.js`、
   `Python.framework`/`NodeMobile.framework` 存在；无遗留 `.so`

## 4. 静态库构建（scripts/ios_libs_build.sh）

为 lxml 提供 `libxml2 2.14.6` + `libxslt 1.1.43` + `libiconv 1.19` 的静态 `.a`：

- 编译工具链用 Python.xcframework 的 `bin/arm64-apple-ios-clang` stub +
  `xcrun --sdk iphoneos --find ranlib` / `strip`；`CFLAGS` 带
  `-isysroot $(xcrun --sdk iphoneos --show-sdk-path) -mios-version-min=15.0`
- 三者都用 `./configure --host=aarch64-apple-ios --prefix=build/ios-libs/prefix
  --disable-shared --enable-static --disable-dependency-tracking`
  - libiconv：`--disable-nls`（**没有** `--disable-tools` 选项）
  - libxml2：`--without-python --without-lzma --with-iconv=$PREFIX`
  - libxslt：`--without-python --without-crypto --with-libxml-prefix=$PREFIX`
- 补丁用 `scripts/ios-libs/patch_lxml_deplibs.py` 应用（lxml 的 `-U0` 补丁格式）
  - `patches/libxml2-2.14.6-backport1.patch`（sha256 `b26c6dbd…`）
  - `patches/libxslt-1.1.43-backport1.patch`（sha256 `b0947696…`）

## 5. 打包与体积优化
`scripts/package_ipa.sh`：
```
WORK=$(mktemp -d); mkdir -p $WORK/Payload; cp -R Runner.app $WORK/Payload/Runner.app
(cd $WORK && zip -qry -9 IosRuntimeProbe-<ver>-unsigned.ipa Payload)
```
- `-9` 压缩级别；`-X` 可选（去掉额外 file attr）
- 产物大小记录在 `build/reports/ipa.sha256`；`arch-checks.txt` 记录关键二进制的
  `lipo -info` + `otool -L`

体积优化清单（v1.0.1 实测 64.2MB → 39.1MB）：

| 项 | 收益 | 位置 |
|---|---|---|
| Node flavor `full` → `lite` | -9.7 MB | `scripts/fetch_runtimes.sh` + `app/runtime-lock/node-runtime.json` |
| 删 Python dev/test 载荷 + SelfTest + lxml 源码 + 测试扩展 | -10.4 MB（+1.4MB 测试框架） | `build_python_runtime.py` `cmd_assemble` `PRUNE_STDLIB` / `TEST_EXTENSIONS` |
| `strip -x` 109 个 framework（跳过 Flutter/App） | ~-0.8 MB | 同上 `STRIP_SKIP` |
| `zip -9` | ~-0.6 MB | `package_ipa.sh` |
| `--obfuscate --split-debug-info=build/symbols` | 0.3~1 MB + Dart 加固 | workflow `flutter build ios` |
| **未做** OpenSSL 去重（`_ssl`/`_hashlib` 各带一份，约 3MB 压缩后） | 需改共享 dylib，改动大 | — |

## 6. AppleFrameworkLoader 与 `.fwork`（核心机制）

iOS App Store 要求二进制扩展只能放在 `Frameworks/*.framework` 里。Python-Apple-support
的 CPython 打了补丁（`patch/Python/Python.patch`）：

- `importlib.machinery.EXTENSION_SUFFIXES` 在 iOS 上变成 `*.fwork` 列表，新增
  `AppleFrameworkLoader`：读取 `.fwork` 文件内容（`Frameworks/<module>.framework/<module>`），
  从 `sys.executable` 所在目录找到 framework 二进制加载；`__file__` 仍指向 `.fwork`。
- `ctypes.CDLL` 也解引用 `.fwork`（patch 里改的 `ctypes/__init__.py`）。
- 所以 `RuntimeBridge.mm` 必须把 `PyConfig.executable` 设成 app 主可执行文件路径
  （`NSBundle.mainBundle.executablePath`），否则 loader 找不到 framework。

**pycryptodome 例外**：它不走 `import` 机制加载 `_raw_*.so`，而是在
`Crypto.Util._raw_api.load_pycryptodome_raw_lib()` 里用 `machinery.EXTENSION_SUFFIXES`
（仍是 `.cpython-312-iphoneos.so` 后缀）拼路径判断 `os.path.isfile`，再 `ctypes.CDLL`。
`.so` 被移进 framework 后只剩 `.fwork`，所以 `build-wheels` 给它的
`lib/Crypto/Util/_raw_api.py` 打了补丁：找不到 `<name>.so` 时回退找 `<name>.fwork` 并直接
`load_lib(fwork_path)`（`ctypes.CDLL` 会再解引用 `.fwork` → framework 二进制）。

## 7. Node.js 24 集成

- `NodeMobile.xcframework` 的 `NodeMobile.h` 只有一个函数：
  `int node_start(int argc, char *argv[])`（内部调 `node::Start`）。
- 进程内**只允许一个 Node 实例**（nodejs-mobile FAQ），所以 `RuntimeBridge` 缓存结果、
  `gNodeStarted` 防重复启动；点第二次按钮直接返回缓存。
- **argv 必须在连续内存**：我们用 `calloc` 一块 buffer + `char *argv[]` 指针表。
- 工作目录 `chdir(Documents)`；stdout/stderr 用 `freopen` + `dup2` 重定向到
  `Documents/node-probe.out`，跑完读回。
- 运行在 `DispatchQueue.global` 后台线程；`node_start` 返回即表示事件循环结束。
- lite flavor 不支持：Inspector、`node:sqlite`、Web Storage、TypeScript type-stripping、
  SEA（Node 26 lite 还去 Temporal/ffi）。

## 8. CPython 3.12 集成要点

- 配置：`PyPreConfig_InitIsolatedConfig` + `PyConfig_InitIsolatedConfig`，
  `utf8_mode=1`、`configure_locale=1`、`write_bytecode=0`、`buffered_stdio=0`、
  `install_signal_handlers=1`、`parse_argv=0`。
- `config.home = <bundle>/python`；`config.executable = bundle executablePath`；
  `module_search_paths` = `<home>/lib/python3.12`、`.../lib-dynload`、`.../site-packages`。
- `Py_InitializeFromConfig` 后主线程持有 GIL，必须 `PyEval_SaveThread()` 释放；
  之后每次执行 `PyGILState_Ensure()` → 跑 `PyRun_SimpleString` / `PyRun_StringFlags` →
  `PyGILState_Release()`。
- `sys.stdout/stderr` 用 `PyRun_SimpleString` 重定向到 `Documents/python-probe.out`
  （iOS 默认走系统 log）。
- 单次 `PyRun_StringFlags(code, Py_file_input, globals, globals)` 执行探针脚本。

## 8.1 PHP 8.3 集成要点

- 来源：`NativePHP/php-bin-mobile` release 4.2.2 的 `ios-4.2.2-php8.3.38.zip`
  （sha256 `e56efde5…`），解出 `Include/` + `Libraries/iphoneos/*.a`，由
  `scripts/fetch_runtimes.sh` 放到 `ios/php/`（gitignore，不落仓）。
- 静态链接：`libphp.a` + `libphp_extras.a` + `libcurl` `libssl` `libcrypto` `libsodium` `libonig`
  `libsqlite3` `libzip` `libxml2` `libz` `libiconv` `libcharset`，外加 `-lresolv`。
  Xcode 设置了 `LIBRARY_SEARCH_PATHS = $(SRCROOT)/php/Libraries/iphoneos` 与
  `HEADER_SEARCH_PATHS = $(SRCROOT)/php/Include/**`，C 标准 `gnu17`。
- **额外扩展（NativePHP 载荷缺这些）**：`scripts/build_php_extras.py` 下载同版本
  `php-8.3.38.tar.xz`（sha256 `c66ae4a6…`），用 iOS SDK 交叉编译
  `mysqlnd` / `mysqli` / `pdo_mysql` / `zip` / `exif` / `calendar` / `ftp` / `soap`
  成 `libphp_extras.a`（ZTS + `ZEND_ENABLE_STATIC_TSRMLS_CACHE=1` 与 `libphp.a` ABI 对齐；
  定义 `MYSQLND_SSL_SUPPORTED`/`MYSQLND_HAVE_SSL`/`MYSQLND_COMPRESSION_ENABLED`/
  `PDO_USE_MYSQLND`/`HAVE_ZIP` 等，include 路径加 `php-src 根` 与 `ext/pcre`）。
  `PhpBridge.c` 覆盖 `php_register_internal_extensions_func`：先调内置
  `php_register_internal_extensions()`，再 `php_register_extensions()` 把 8 个模块
  入口注册进 module_registry，依赖排序 / MINIT / RINIT 全走 PHP 原生流程。
- 默认启用（php.ini）：mysqlnd/mysqli/pdo_mysql、sqlite3/pdo_sqlite、zip、exif、
  calendar、ftp、soap、curl、openssl、mbstring、dom/simplexml/xmlreader/xmlwriter、
  zlib、sodium、iconv 全部可用；opcache 编译在 `libphp.a` 内（NativePHP 的 main.c
  把 `zend_extension_entry` 静态注册，`opcache.enable=1`，JIT 在 iOS 不可用故关闭）。
- `libphp.a` 是 **ZTS=1** 构建 → `php_embed_init` 与之后所有调用必须同线程
  （`ios/Runner/PhpBridge.c` 起专用 pthread，`dispatch_semaphore` 串行化）。
  输出用 `php_embed_module.ub_write` 回调捕获到内存缓冲，运行结束写 `Documents/php-probe.out`；
  错误日志走 `log_message` 回调。
- `libphp.a` 内编入 `nativephp` 扩展，引用 `NativePHPCall`/`NativePHPCan`/
  `NativeElement_*`/`NativeUI_*` 宿主符号 — 探针不跑它们，`PhpBridge.c` 提供空桩。
- 每次 `runPhpProbe` 写 `Documents/php-probe.ini`（memory_limit、sys_temp_dir、
  session.save_path、upload_tmp_dir 指到沙盒，并显式启用 mysqli/pdo_mysql/mysqlnd、
  sqlite3、zip、exif、calendar、ftp、soap、opcache 等全部扩展）并以 `PHPRC` 传入；
  `chdir(Documents)` 供脚本相对路径落盘。
- OpenSSL 3 的 `openssl_pkey_new()` 需要配置文件（iOS 无系统 `openssl.cnf`）；探针在
  `Documents/openssl-probe.cnf` 写最小 `[req]` 配置并 `setenv("OPENSSL_CONF", ...)`。
- 探针 `probe.php` 覆盖：extensions 清单（含 mysqlnd/mysqli/pdo_mysql/zip/exif/calendar/
  ftp/soap）/JSON/PCRE/mbstring(GBK 往返)/openssl(AES+RSA)/curl(zlib)/dom+libxml/
  simplexml+xmlreader/sqlite3/pdo_sqlite/mysql drivers/zip roundtrip/exif+calendar/
  ftp+soap/sodium/iconv+base64/file/opcache，末尾 `PROBE_PHP_RESULT: PASS|FAIL`。

## 9. GitHub Actions workflow（.github/workflows/build-ios.yml）

`runs-on: macos-26`，步骤：
1. checkout + `actions/setup-python@v5` (3.12) + `subosito/flutter-action@v2` (3.47.2)
2. `flutter doctor` / `pub get` / `analyze --no-pub`
3. `bash scripts/fetch_runtimes.sh`
4. `bash scripts/ios_libs_build.sh`
5. `python3 scripts/build_python_runtime.py prepare|venv|build-wheels`
6. `flutter build ios --release --no-codesign --no-pub --obfuscate --split-debug-info=build/symbols`
7. `python3 scripts/build_python_runtime.py assemble|verify build/ios/iphoneos/Runner.app`
8. `bash scripts/package_ipa.sh build/ios/iphoneos/Runner.app`
9. 生成 `build/reports/build-evidence.txt`；上传 artifact `ios-runtime-probe-unsigned-ipa`
10. tag `v*` 时 `gh release create/upload` 五资产（IPA + 三报告 + 隐含 sha256）

时间线：整个 job ~10-12 分钟（Flutter 装好缓存后）。

## 10. 排障速查

| 症状 | 先查 |
|---|---|
| `Build libiconv…` 失败 | 下载 URL 404 / 补丁应用失败（看 stderr 哪一行） |
| `build-wheels` 报 `is not Mach-O arm64` | `file` 输出格式（用包含 `Mach-O`+`arm64` 判定）；确认 PATH 里 stub 编译器在前 |
| `create iOS cross venv` 失败 | `make_cross_venv.py` 退出码 + stderr（脚本已打印诊断） |
| `Build iOS app` 编译错误 | 看 `ios/Runner/*.mm` 的类型；Xcode 日志里会有 `Semantic Issue (Xcode)` |
| verify 报 missing framework | 模块名计算（leaf 到第一个点）；`.so` 转换时 base 目录是 `lib-dynload` 还是 `site-packages` |
| 真机运行 Python 报 `No module named Crypto…` | pycryptodome `_raw_api.py` 补丁是否生效、`.fwork` 是否存在 |
| 真机全崩（SIGSEGV） | `dumpsys dropbox` 取栈；多半是 framework 没签（自签工具要重签 `Frameworks/*.framework`） |
