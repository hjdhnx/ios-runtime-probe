# 移植到 DsPlayerOpen（iOS 内嵌 PHP 8.3 运行时）施工手册

> 状态：已实施（v1.2.0 探针真机 PASS；本文为移植指引，目标仓 DsPlayerOpen 尚未接入 PHP 原生运行时）

本文面向 **DsPlayerOpen**（或任何 Flutter iOS 工程）把本仓验证过的 **PHP 8.3.38
静态运行时** 接进自己 App 进程内。照抄下面的产物、文件、构建设置与约束即可，
不用重新踩一遍坑。

## 1. 编译好的运行时在哪（直接拿）

已编译产物不落 git（体积 40MB+），有两个来源，任选其一：

### 1.1 下游直接拿：「PHP 运行时载荷包」（推荐）

从 GitHub Release 下载（每个 `v*` 版本都附带）：

```
https://github.com/hjdhnx/ios-runtime-probe/releases/download/<tag>/IosPhpRuntime-8.3.38-arm64.tar.gz
https://github.com/hjdhnx/ios-runtime-probe/releases/download/<tag>/IosPhpRuntime-8.3.38-arm64.tar.gz.sha256
```

压缩包内容（解压后顶层目录 `IosPhpRuntime-8.3.38-arm64/`）：

```
php/Include/                 PHP 头（php_embed SAPI：php_embed.h / main/ / Zend/ / TSRM/ / ext/）
php/Libraries/iphoneos/
  libphp.a                   PHP 8.3.38 本体（NativePHP/php-bin-mobile 4.2.2 静态库）
  libphp_extras.a            mysqlnd / mysqli / pdo_mysql / zip / exif / calendar / ftp / soap
  libcurl.a libssl.a libcrypto.a libsodium.a libonig.a libsqlite3.a libzip.a
  libxml2.a libz.a libiconv.a libcharset.a
MANIFEST.sha256              包内每个文件的 SHA-256
README.txt                   目录说明 + 许可
```

校验：`shasum -a 256 -c IosPhpRuntime-8.3.38-arm64.tar.gz.sha256`，解压后可在包根
`shasum -a 256 -c MANIFEST.sha256`。

> 载荷包由 `scripts/package_php_runtime.sh` 在 CI 的 tag 构建中打包，内容是
> `fetch_runtimes.sh` 下载的 NativePHP 上游包 + `build_php_extras.py` 交叉编译出的
> `libphp_extras.a`，即与探针 IPA 完全同源的二进制。

### 1.2 从上游重建（不想依赖本仓 Release 时）

两步，都在 macOS / GitHub Actions `macos-26` 上跑：

1. `bash scripts/fetch_runtimes.sh` — 按 `app/runtime-lock/php-runtime.json` 的
   URL + SHA-256 从 `bin.nativephp.com` 下载 NativePHP 4.2.2 的 `ios-4.2.2-php8.3.38.zip`，
   解出 `ios/php/{Include,Libraries}`（`Libraries/iphonesimulator` 一并落盘，模拟器可用）。
2. `python3 scripts/build_php_extras.py build && python3 scripts/build_php_extras.py verify`
   — 下载 `php-8.3.38.tar.xz`（sha256 钉死），用 iOS SDK 交叉编译 8 个扩展为
   `ios/php/Libraries/iphoneos/libphp_extras.a`，并校验 8 个 `*_module_entry` 符号存在。

产物布局就是 1.1 压缩包里的 `php/Include` + `php/Libraries/iphoneos`。

> 上游原生载荷（不含 extras）也可直接拿：
> `app/runtime-lock/php-runtime.json` → `php.url` / `php.sha256`。

## 2. 接入清单（五步）

### 2.1 放文件

| 从本仓拷 | 到 DsPlayer |
|---|---|
| `ios/Runner/PhpBridge.h` / `PhpBridge.c` | `ios/Runner/Runtime/PhpBridge.h` / `PhpBridge.c` |
| `ios/Runner/probe.php`（可选，验收用） | `ios/Runner/Runtime/probe.php`（进 bundle Resources） |
| 运行时载荷 `php/`（1.1 解压） | `ios/runtime/vendor/php/`（`ios/.gitignore` 排除） |
| `scripts/build_php_extras.py` | `ios/runtime/scripts/build_php_extras.py` |
| `app/runtime-lock/php-runtime.json` 的 `php` 段 | `ios/runtime/runtime-lock/php-runtime.json` |

DsPlayer 应同时更新 `ios/runtime/scripts/fetch_runtimes.sh` 增加 PHP 段（照抄本仓
`scripts/fetch_runtimes.sh` 的 PHP_URL/PHP_SHA/fetch/解压），并在构建前跑
`build_php_extras.py`。若直接下载 1.1 载荷包，则只需解压到 `ios/runtime/vendor/php/`，
不用编。

### 2.2 Xcode 工程（`ios/runtime/xcode_wire_runtime.rb` 追加）

对 `Runner` target 的所有 build configuration 写入（本仓 `project.pbxproj` 同款）：

- `GCC_C_LANGUAGE_STANDARD = gnu17`（PHP 头需要 C17 的 `bool`/`_Bool`；原来若是 gnu99 必改）
- `HEADER_SEARCH_PATHS += "$(SRCROOT)/runtime/vendor/php/Include/**"`
- `LIBRARY_SEARCH_PATHS += "$(SRCROOT)/runtime/vendor/php/Libraries/iphoneos"`
- `OTHER_LDFLAGS +=`（**顺序照抄：`-lphp_extras` 必须在 `-lphp` 前**）
  ```
  -lphp_extras -lphp -lcurl -lssl -lcrypto -lsodium -lonig -lsqlite3 -lzip
  -lxml2 -lz -liconv -lcharset -lresolv
  ```
- 把 `PhpBridge.c` 加入 Sources（会话 `PhpBridge.h` 入组）。

> 不需要 Embed 任何 framework —— PHP 全部静态链接进主可执行文件，包体只增 ~0.8MB
> （相对不含 PHP），如果 DsPlayer 只接 PHP 一个运行时（不接 Python/Node），
> 静态链接反而减少动态库加载开销。
>
> 如果 DsPlayer 的 Pods 里已经有 OpenSSL 等符号，注意与本静态库重复符号：本仓
> 验证过的组合是这 12 个 `.a` 全用同一构建（NativePHP 载荷），不要混入别的版本。

### 2.3 原生桥（`RuntimeHost.mm` 或 `PhpBridge.c` 直接对上通道）

`PhpBridge.c` 就是最小可用实现，**建议整文件照抄**，只需按 DsPlayer 的入参形态
扩展一个入口（见 §3）。要点：

1. **专用 pthread + 信号量**：`php_embed_init` 与之后所有 PHP 调用必须同一线程
   （构建是 **ZTS=1**，TSRM 状态线程本地）。`PhpBridge.c` 用 `g_php_thread` +
   `g_work_sem`/`g_done_sem`，外面用 `g_run_lock` 串行化。
2. **只 init 一次**：`php_embed_shutdown()` 会 `tsrm_shutdown()`，之后不能再
   `php_embed_init`（TSRM 不可重入）。要重启只能整个进程重来——探针里是常驻线程
   循环收任务，不 shutdown。
3. **`PhpBridge.c` 已做的三件事**：
   - 覆盖 `php_embed_module.ub_write` / `log_message` 捕获输出到内存缓冲（运行完
     写文件；DsPlayer 应改成返回 NSString/NSData）；
   - 覆盖 `php_register_internal_extensions_func` 钩子，把 `libphp_extras.a` 的
     8 个模块（mysqlnd/mysqli/pdo_mysql/zip/exif/calendar/ftp/soap）在
     `php_module_startup` 时注册进内置模块表；
   - 给 `libphp.a` 里 `nativephp` 扩展引用的宿主符号
     `NativePHPCall`/`NativePHPCan`/`NativeElement_*`/`NativeUI_*` 提供**空桩**
     （链接必需，探针不调用）。
4. **php.ini**：`PhpBridge.c` 用 `PHPRC` 指 `Documents/php-probe.ini`，写
   `sys_temp_dir/session.save_path/upload_tmp_dir` 指向沙盒 + 显式启用全部扩展
   （见本仓 `ios/Runner/RuntimeBridge.mm` 的 `runPhpProbe`，完整 ini 字符串可直接
   复制；DsPlayer 应写到自己的 `Application Support/php.ini`）。
5. **OpenSSL conf**：`openssl_pkey_new()` 依赖配置文件，写一份最小
   `openssl-probe.cnf` 到沙盒并 `setenv("OPENSSL_CONF", ...)`（同 `RuntimeBridge.mm`）。
6. **cwd**：`chdir(Documents)`（iOS 无 `/tmp`，源里 `getcwd()` 写文件必须落到沙盒）。

### 2.4 Dart/原生通道对接（两选一）

- **最小**：照本仓 `AppDelegate.swift` 的 `runPhp` 分支 + `RuntimeChannel.runPhp()`
  （`lib/runtime/runtime_channel.dart`）挂一个 `MethodChannel` 方法，后台队列调用
  `RuntimeBridge.runPhpProbe` 级别的同步方法，主线程回结果。
- **并进 DsPlayer 现有通道**：DsPlayer 已有 `com.dsplayer/native_runtime` 通道
  （`IosNativeRuntime`，`AppDelegate.swift` 里 `DsRuntimeBridge.register`），在
  `RuntimeHost.mm` 加 `+ (NSDictionary *)runPhp:...` 并在 `DsRuntimeBridge.swift`
  的 switch 加 case（命名沿用 `py.*`/`node.*` 风格，如 `php.run`）。
  同样加 `probe` 字段（`phpLib`/`phpFramework` 存在性）供 Dart 判定能力可用，
  缺产物时不注册 → Dart 侧报「运行时不可用」，**不要静默回退 iSH**（与 py/node
  2026-12-20 拍板一致）。

### 2.5 验收

装真机后跑 `probe.php`（或 DsPlayer 自己的 PHP 冒烟）：期望输出包含
`PROBE_PHP_RESULT: PASS`，且逐项 `OK`：
extensions loaded（含 mysqlnd/mysqli/pdo_mysql/zip/exif/calendar/ftp/soap）、
json、pcre、mbstring、openssl AES+RSA、curl、zlib、hash、dom、simplexml+xmlreader、
sqlite3、pdo_sqlite、**mysql drivers**（`pdo_drivers=mysql ... connect_errno=...`）、
zip roundtrip、exif+calendar、ftp+soap、opcache、sodium、iconv、file、ini_set。
v1.2.0 已由用户在 iPhone 真机实测 PASS（含 MySQL 日志）。

## 3. DsPlayer 特有适配点（重要，需要自己实现并真机验）

本仓探针只验证了「跑一个脚本文件、输出捕获」，DsPlayer 的 PHP 源网关
（`lib/services/gateway/php_source_router.dart`）是另一套形态，移植时要做：

1. **不再是 `Process.start`**：iOS 禁 fork/exec，现在 DsPlayer 是
   `Process.start(runtime.exe, [shim, query, host, encodeFull(file)])`。接入原生
   PHP 后改成调用 `RuntimeHost` 的 PHP 入口，参数以 **argv 数组**传给
   `php_embed_init(argc, argv)`（`php_embed.c` 有 `register_argc_argv=1`，会填
   `$argv/$argc` 和 `$_SERVER['argv']`；`PhpBridge.c` 现在固定 `argc=0`，需给
   `php_probe_run` 加 argv 变体）。
   > 注意：argv 字符串须在 `php_embed_init` 返回前保持有效（init 内做
   > `php_request_startup` 时复制进 zval）。多次调用想换 argv 的语义未经真机验证，
   > 建议每次请求独立传入、或先只在首请求建好 argv 后复用同一套（对应 shim
   > 参数固定 3 个的现状，简单）。
2. **`php -S` 本地服务不可用**：embed SAPI 没有 CLI 内置服务器。DsPlayer 的
   PHP 服务（`plugins/php-runtime` t4_demo 的 `index.php`/`config.php` 直出形态）
   不能再让 PHP 自己监听端口；可选方案：由 Dart 侧本地网关收请求，逐请求调用
   embed PHP 执行入口脚本并把 `$_GET/$_POST/$_SERVER` 按 shim 方式注入。此路径
   **未在真机验证**，动工前先做可行性 Spike。
3. **`$argv` 与 CLI 行为差异**：embed SAPI 下 `PHP_SAPI == 'embed'`，`php_sapi_name()`
   不是 `cli`；依赖 `PHP_SAPI === 'cli'` 判分支的源需要走 shim 注入
   `$_SERVER['REQUEST_METHOD']` 等字段（本仓探针里已确认 embed 下 `$_SERVER`
   由 `register_server_variables` 提供，`RequestBridge` 也需自己填）。
4. **扩展清单**：本运行时不含 `gd`/`intl`/`mysqli_*` 之外的 mysql 旧驱动
   （`ext/mysql` 已移除）；`t4_demo` 用到的 curl/openssl/mbstring/dom/simplexml/
   gzdecode/hash 全部包含。若后续需要 `gd`/`intl`/`pdo_pgsql` 等，按
   `scripts/build_php_extras.py` 的 `EXTENSIONS`/`DEFINES` 增加并重编
   `libphp_extras.a`。
5. **禁止假设 `exec/system/popen` 可用**：iOS 沙盒无法 fork/exec；`t4_demo` 里
   `lib/spider.php` 有 1 处 `system` 调用属已知限制，源侧应避免。
6. **opcache**：编译在 `libphp.a` 内（NativePHP 的 `main.c` 静态注册了
   `zend_extension_entry`），默认 `opcache.enable=1`（iOS 无 JIT，`opcache.jit=disable`）。
   embed SAPI 不在 PHP 官方支持 SAPI 列表（NativePHP 自己对 opcache 打了 SAPI 检测
   补丁），探针实测 `opcache_get_status()['opcache_enabled'] == true`。

## 4. 移植踩坑清单（照抄避坑）

| 坑 | 处置 |
|---|---|
| C 标准 gnu99 编 PHP 头报 `unknown type name 'bool'` | 改 `GCC_C_LANGUAGE_STANDARD = gnu17` |
| 链接 `Undefined symbols: _NativePHPCall` | `PhpBridge.c` 空桩（链接需要） |
| 链接 `_mysqlnd_module_entry` 找不到 / 运行 `.so` 模块加载失败 | 8 个模块静态编入 `libphp_extras.a`，用 `php_register_internal_extensions_func` 钩子注册（不要试图用 `extension=*.so`——iOS 无 dlopen 路径） |
| zip 编不过 `pcre2lib/pcre2.h` | include 加 php-src 的 `ext/pcre` 目录（`build_php_extras.py` 已处理） |
| `libphp_extras.a` 找不到符号 | `OTHER_LDFLAGS` 里 `-lphp_extras` 放 `-lphp` 前 |
| `php_embed_init` 在非固定线程调用随机崩 | ZTS 构建：全部 PHP 调用固定在一个专用 pthread（`dispatch_semaphore` 换线程） |
| `php_embed_shutdown` 后再 `php_embed_init` 崩 | TSRM 不可重入；只 init 一次，常驻线程循环 |
| `openssl_pkey_new()` 返回 false | 写最小 `openssl.cnf` 并 `OPENSSL_CONF` 指过去 |
| `mysqlnd` 连 MySQL 8 的 caching_sha2_password 报认证失败 | 编译时需 `MYSQLND_HAVE_SSL` + `MYSQLND_SSL_SUPPORTED`（`build_php_extras.py` 已定义），运行时 OpenSSL 可加载 |
| `mysqli_report(MYSQLI_REPORT_OFF)` 返回值当 mode 回写报类型错 | 它返回 void；设一次即可，别「恢复旧 mode」 |
| `strip -x` 跳过 `Python.framework` 这类 fat 文件 | Mach-O 魔数判断要同时认 `0xfeedfacf` 与 `0xcafebabe`（本仓已修） |
| 体积膨胀 | `strip -x` Runner 与 framework；PHP 全部静态链接；参考 v1.2.0 探针 IPA 47.15MB（三个运行时全含） |

## 5. 验收环境与参考

- 探针仓 Release：`v1.2.0`（IPA 47,146,387 字节，sha256
  `bc4fd9eeef2403d879e9183c80f00cc3e776ff4d632f20f8e19707129c373e57`）
- 构建流程：`.github/workflows/build-ios.yml`（`macos-26`，Flutter 3.47.2）
- 运行原理与每步在干嘛：`docs/IOS-RUNTIME-INTEGRATION.md` §8.1
- 版本/决策/踩坑史：`docs/PROJECT-HISTORY.md`
- 许可：PHP License 3.01 + OpenSSL Apache-2.0 + curl MIT + SQLite 公有领域 +
  libxml2 MIT + oniguruma BSD + sodium ISC + zlib + libzip BSD + libiconv LGPL
  （分发时随包附 `LICENSE`；`php-8.3.38.tar.xz` 内含 `LICENSE` 文件）。
