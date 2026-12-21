# 项目来龙去脉

> 仓库：https://github.com/hjdhnx/ios-runtime-probe
> 状态：v1.2.0 已发布（2026-12-21，三运行时 Node 24 + CPython 3.12 + PHP 8.3.38，PHP 含 MySQL/zip/exif/calendar/ftp/soap 扩展并默认启用）；真机 PHP 探针实测 PASS（用户确认 MySQL 等日志正常）

## 1. 起因与目标

原始输入是一份 `tmp/ios研究/ios_node24_python312_integration.md` 调研文档，要求验证
「在 iOS App 沙盒内嵌原生 Node.js 24 + CPython 3.12，能在真机跑用户导入的 JS / Python
项目」。本轮**只做最小探针**，不做完整产品：

1. Flutter App 内嵌 **Node.js 24**（arm64）与 **CPython 3.12**（arm64）；
2. 点击按钮分别运行 JS / Python 冒烟脚本，打印版本、内置模块、9 个第三方 Python 依赖
   的 import 与功能检查结果；
3. 其它 9 个 Python 依赖：`requests`、`lxml`、`pycryptodome`、`pyquery`、
   `beautifulsoup4`、`jsonpath==0.82.2`（本地 wheel）、`json5`、`jinja2`、`cachetools`
   （含必需传递依赖与 `markupsafe` 原生 `_speedups`）；
4. **所有编译与打包只在 GitHub Actions macOS Runner 上做**，产出**未签名 IPA**，
   由用户自行签名安装（不接签名、不接 TestFlight / App Store）；
5. 不新造运行时，使用上游现成构建：
   - Node：`fogtape/nodejs-mobile` 的 `v24.22.1-0` Release 资产
   - Python：`beeware/Python-Apple-support` 的 `3.12-b14` Release 资产

技术约束来自 DsPlayer：Flutter 3.47.2 / Dart 3.13.2、办公环境是 Windows（无 macOS），
所以必须云端构建。

## 2. 关键决策（当时为什么这么选）

| 决策 | 选择 | 原因 |
|---|---|---|
| Python 运行时来源 | 直接用 Python-Apple-support 预编译 XCFramework | 省去在 CI 里从 CPython 源码编译（~1-2h），用户同意 |
| Node 运行时来源 | 直接用 nodejs-mobile 预编译 `NodeMobile.xcframework` | 同上；不重编 Node 源码 |
| 第三方原生扩展 | lxml / pycryptodome / MarkupSafe 从 sdist **在 CI 里交叉编译** | PyPI 没有它们的 iOS wheel（实测 lxml/pycryptodome 全版本 0 个 iOS wheel），且不能用桌面 wheel 冒充 |
| lxml 依赖库 | 静态编 `libiconv 1.19` / `libxml2 2.14.6` / `libxslt 1.1.43` | lxml 的 `--static-deps` 原生支持这套组合，还能避免 iOS 上不存在系统 `xml2` 的问题 |
| 构建载体 | 新建独立仓库 `ios-runtime-probe`，不污染 DsPlayer | 用户明确要求独立项目；公开仓库可用免费 Actions（私有仓库曾额度阻断） |
| `jsonpath` 0.82.2 | 复用 DsPlayer 的本地 wheel（`app/wheels/`），构建期 SHA256 + 元数据 + 表达式校验 | PyPI 从无该 wheel（且 0.83 已改名 jsonpath-ng），必须用指定的 0.82.2 |
| 未签名包形态 | `Payload/Runner.app` 直打包成 IPA | 用户用 Sideloadly 类工具自签；`--no-codesign` 后本就不能直接装 |
| 日志组件 | 纯 Flutter 自实现（`lib/main.dart`，含清空/自动滚底/颜色分 tag） | 需求「简单界面 + 日志区域」，参考 DsPlayer 悬浮日志风格但不引依赖 |
| Node flavor | v1.0.0 先用 `full`，v1.0.1 换 **`lite`** | 实测 DsPlayerOpen 全仓无 `node:sqlite`/`inspector`/`node:sea` 依赖，换 lite 省 ~9.7MB（IPA 压缩后） |
| 探针执行 | 每次点击即运行内置脚本；native 侧串行执行 | 最小探针目标；Node/Python 各自只执行一次探针（Node 进程内只支持一个实例） |

## 3. CI 演进时间线（按提交真实还原）

| 提交 | 事件 | 结果 |
|---|---|---|
| `d933937` | 初始版本：项目骨架 + Swift/ObjC++ 桥接 + 构建脚本 + workflow | 排队运行成功进入构建 |
| `0c85eeb` | 第 1 次失败修复：libxslt 下载 URL 目录写错（`/1.1.43/` → 应为 `/1.1/`）；预装 Python 3.12 宿主；去掉 libiconv 不支持的 `--disable-tools` | libiconv/libxml2/libxslt 编过 |
| `8352154` | 修复：`.so` → framework 转换时模块名要取文件名第一段去 ABI 后缀（`_raw_aes.abi3.so` → `_raw_aes`） | 组装逻辑正确 |
| `0c85eeb` 后 | venv 步骤报 `platform 检查 exit 1` | 实际是 cross venv 首次运行在 stdout 捕获上失败；改为打印诊断 stderr 再判断（`1448a48`） |
| `58e229a` | verify 期望路径写错：`pyquery` 是包（`pyquery/__init__.py`）不是单文件 | — |
| `8992a0f` | Mach-O 检查过严：`file` 输出是 `Mach-O 64-bit dynamically linked shared library arm64`，修正为包含判定 | MarkupSafe / lxml / pycryptodome 三个 iOS arm64 wheel 全部构建通过 |
| `f2751b1` | Flutter iOS 编译失败：把 `NSString **` 传给了需要 `NSError **` 的 API | 改成独立 `NSError *readError`；随后 Build iOS app 成功 |
| `4985762` | verify 增强：断言 `probe.py`/`probe.js` 及 `Python.framework`/`NodeMobile.framework` 二进制在 bundle 内 | v1.0.0 Tag 构建成功后 `success` |
| **v1.0.0** | 发布：`IosRuntimeProbe-1.0.0-unsigned.ipa` **64,244,990 字节**，sha256 `3c33d8d7…` | 用户真机自签验证：Python 全 OK PASS / Node 全 OK PASS（截图） |
| `14caaa4` | 体积优化：Node 换 lite、Python 裁剪、strip -x、zip -9、obfuscate，升 1.0.1+2 | IPA 降到 **40,991,224 字节**（-36%） |
| `fe840ca` | strip 只处理 Python/Node 扩展，跳过 Flutter.framework / App.framework（AOT 快照） | CI success |
| **v1.0.1** | 发布：`IosRuntimeProbe-1.0.1-unsigned.ipa` **40,991,224 字节**，sha256 `1be70bbb…` | 用户真机验证继续 PASS |
| 2026-12-21 | 第 3 个原生运行时 **PHP 8.3.38**（NativePHP/php-bin-mobile 4.2.2 的 iOS arm64 静态库，含 curl/openssl/zlib/mbstring/dom/sqlite3/sodium 等 27 个扩展）：`ios/Runner/PhpBridge.c`（专用 pthread + `php_embed_init` + `ub_write` 捕获 + nativephp 扩展宿主符号空桩）、`probe.php`（19 项检查）、UI 第三按钮「运行 PHP」、`app/runtime-lock/php-runtime.json`、升 1.1.0+3 | CI 构建真机验收待做 |
| 2026-12-21 | **PHP 扩展补齐 + 体积精简**（v1.1.0 tag 发布后）：`scripts/build_php_extras.py` 从 PHP 8.3.38 源码交叉编译 `mysqlnd/mysqli/pdo_mysql/zip/exif/calendar/ftp/soap` 成 `libphp_extras.a`，`PhpBridge.c` 钩 `php_register_internal_extensions_func` 注册；php.ini 默认启用全部扩展（含 opcache）；修 `build_python_runtime.py` 裁剪顺序 bug（`Crypto/SelfTest`/lxml 源码原先在解包前删=白剪）；补剪 `unittest`/`venv` + `doctest/pydoc/pdb/turtle/cgitb`；`strip -x` 扩到 Runner 与 fat 框架（Python.framework 省 1.1MB） | IPA 48.26MB → **47.15MB**，Runner 23.36MB（+0.8MB 扩展）带完整 8 个新模块入口；升 1.2.0+4，CI success |

其它一次性和过程性修复：

- `scripts/build_python_runtime.py` 里 pycryptodome 的 `_raw_api.py` 打了 `.fwork` 回退补丁
  （见 `IOS-RUNTIME-INTEGRATION.md` §「.fwork 与 ctypes」）
- Node argv 内存必须连续（`node_start` 的 libuv 要求），桥接里改用 calloc 连续块 + 指针表
- Python GIL：`Py_InitializeFromConfig` 后 `PyEval_SaveThread()` 交还 GIL，probe 用
  `PyGILState_Ensure/Release`（`RuntimeBridge.mm`）

## 4. 踩坑清单（直接照抄避坑）

1. **libxslt 的 GNOME 下载目录是 `/1.1/` 不是 `/1.1.43/`**（`libxml2` 才是 `/2.14/` 主次版本目录）
2. **Python-Apple-support 的交叉编译桩**在 `Python.xcframework/ios-arm64/bin/`：
   `arm64-apple-ios-clang`/`clang++`/`ar`/`strip`，依赖环境变量
   `IPHONEOS_DEPLOYMENT_TARGET`，`IOS_SDK_VERSION` 可选。把它们放 PATH 前部，setuptools
   就会用 `sysconfig` 里的 `CC=arm64-apple-ios-clang` 正确交叉编译。
3. **cross venv**：`python -m venv` 出来的 macOS venv 要跑
   `Python.xcframework/ios-arm64/platform-config/arm64-iphoneos/make_cross_venv.py <venv>`，
   之后解释器会报告 `sys.platform=ios` / `multiarch=arm64-iphoneos`，`pip wheel` 产出的
   轮子 tag 才是 `ios_13_0_arm64_iphoneos`（注意实际还用 `IPHONEOS_DEPLOYMENT_TARGET=15.0`
   统一；`iphoneos` 后缀由 `SOABI=cpython-312-iphoneos` 决定）。
4. **lxml 静态编**：`--static` + `--without-cython` + `LXML_STATIC_*` 环境变量。补丁
   `libxml2-2.14.6-backport1.patch` / `libxslt-1.1.43-backport1.patch` 是 lxml 6.2 的
   官方 backport；它们**无上下文行**（`-U0` 格式），GNU `patch` 会在某些 hunk 上失败，
   所以用 lxml 自带的 `patch_lxml_deplibs.py`（已拷入 `scripts/ios-libs/`）来应用。
5. **`.fwork` 与 `ctypes`**：iOS 上 Python 扩展是 `Frameworks/<module>.framework/<module>`
   + 原地 `.fwork` 占位（CPython 打了 AppleFrameworkLoader 补丁）。但 pycryptodome 自己用
   `ctypes.CDLL` 拼 `<name><EXT_SUFFIX>`（`.so`）路径加载，找不到文件；构建时给它
   `lib/Crypto/Util/_raw_api.py` 的 `load_pycryptodome_raw_lib` 打了 `.fwork` 回退补丁。
   （Python 自带 `ctypes` 补丁已能解引用 `.fwork`。）
6. **framework 命名**：取文件名第一个 `.` 前的部分作为叶名（`_raw_aes.abi3.so` → `_raw_aes`），
   目录路径点号拼接（`Crypto.Cipher._raw_aes`）；不能把整个文件名当模块名。
7. **NodeMobile `argv` 必须连续内存**（libuv 要求），不能用多个 `strdup` 指针数组。
8. **`NSError **` 类型**：`NSString stringWithContentsOfFile:encoding:error:` 要传 `NSError **`，
   不要复用 `NSString *error`。
9. **CI 上 macOS 的系统 `sha256sum` 不存在**，脚本用 `shasum -a 256`。
10. **脚本 `__pycache__` 别提交**（曾误提交，后 `git rm --cached` 并 gitignore）。
11. **`strip -x`**：只删 local 符号，保留导出符号；跳过 `Flutter.framework`、`App.framework`。
12. **体积裁剪清单**：只删 `test/idlelib/ensurepip/tkinter/lib2to3/pydoc_data/turtledemo`
    与 `Crypto/SelfTest`、`lxml/includes` + `.pyx/.pxi/.pxd/.h`、14 个 `_test*` 扩展；
    **不要动** `encodings`、`lib-dynload` 常用扩展、`site-packages` 里探针要 import 的包。
13. **上传 artifact 时文件数多**（126 个 framework 时），artifact zip 约 62.8MB，上传 ~2s（runner 侧）。

## 5. 版本发布记录

| 版本 | Tag | 提交 | IPA 字节数 | SHA256 | 说明 |
|---|---|---|---:|---|---|
| v1.0.0 | `v1.0.0` | `4985762` | 64,244,990 | `3c33d8d7edd996852edad7c056563d7bf174123c1ae57511068f920f0d3adac3` | 首版，Node full + 全量 Python |
| v1.0.1 | `v1.0.1` | `fe840ca` | 40,991,224 | `1be70bbeba7ab7e95517ce0a71dc2f44d69a9dcfca0ffa66133a25f0683be429` | 体积优化版（-36%），Node lite |
| v1.1.0 | `v1.1.0` | `9f4d309` | 48,255,101 | `ed76e291f573741f21dac3df0339c50bcad870f47e01a0da9b3aab4abbdfe758` | 第 3 个原生运行时 PHP 8.3.38（含 curl/openssl/zlib/mbstring/dom/sqlite3/sodium 等 27 个扩展） |
| v1.2.0 | `v1.2.0` | `45d372c` | 47,146,387 | `bc4fd9eeef2403d879e9183c80f00cc3e776ff4d632f20f8e19707129c373e57` | MySQL(mysqlnd/mysqli/pdo_mysql)+zip/exif/calendar/ftp/soap 交叉编入 + 全部默认启用 + Python 裁剪修复 + strip Runner/fat 框架（IPA -1.1MB） |
| v1.2.1 | `v1.2.1` | `9346381` | 47,146,387 | `bc4fd9eeef2403d879e9183c80f00cc3e776ff4d632f20f8e19707129c373e57` | 发布可复用载荷 `IosPhpRuntime-8.3.38-arm64.tar.gz`（12,834,531 字节，sha256 `1a098e9a4d71044cd335a4ed2bbf31c449010d9364c2c804732aabbc4a31d358`）+ 移植手册 docs/DSPLAYER-PORTING.md；IPA 与 v1.2.0 同源；载荷校验通过（571 文件 MANIFEST 全 OK，`libphp_extras.a` 8 符号，全 arm64） |

资产（Release 每版 6 个）：`IosRuntimeProbe-<ver>-unsigned.ipa`、
`IosPhpRuntime-8.3.38-arm64.tar.gz` + `.sha256`、`build-evidence.txt`、
`arch-checks.txt`、`frameworks.txt`。载荷包给其它 iOS 工程（DsPlayerOpen）直接拿，
见 [DSPLAYER-PORTING.md](DSPLAYER-PORTING.md)。
