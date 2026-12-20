# 新增一个原生运行时（如 PHP）的适配清单

> 结论前置：本仓库的管线是「**预编译或 CI 交叉编译出 iOS arm64 的 XCFramework/静态库 →
> 放进 Runner.app → ObjC++ 桥接调它 → 探针脚本跑通**」。PHP、Lua、ruby 这类都能套这个模板，
> **但每个运行时的最大难点不同，先做可行性 Spike 再动工**。
>
> **PHP 已实测落地（2026-12-21）**：PHP 8.3.38 走 **NativePHP/php-bin-mobile release 4.2.2**
> 的 iOS arm64 静态库（`Include/` + `Libraries/iphoneos/*.a`，`bin.nativephp.com` 清单
> `https://bin.nativephp.com/main/4.2.2.json`），**不走交叉编译**。实测要点：
>
> - 静态库一共 12 个 `.a`，必须全部链接：`libphp.a` + `libcurl` `libssl` `libcrypto`
>   `libsodium` `libonig` `libsqlite3` `libzip` `libxml2` `libz` `libiconv` `libcharset`，
>   外加 `-lresolv`。
> - `libphp.a` 是 **ZTS=1** 构建 → `php_embed_init` 与之后所有 PHP 调用**必须同一线程**。
>   探针用专用 pthread（`ios/Runner/PhpBridge.c`），请求结束不能 `php_embed_shutdown`
>   （TSRM 会 `pthread_key_delete` 后 `tsrm_startup` 不再可重入；要重启只能整个进程重来）。
> - `libphp.a` 里编进了 **nativephp 扩展**，其函数表引用 `NativePHPCall`/`NativePHPCan`/
>   `NativeElement_*`/`NativeUI_*` 这些 Swift 侧符号；探针不跑它们，在 `PhpBridge.c` 里给空桩即可。
> - 该构建**无 `zend_extension=opcache` 加载路径**（opcache 编译进去了，`opcache.enable=0` 默认）；
>   **`nativephp` 扩展名会在 `phpinfo()`/`extension_loaded('nativephp')` 可见，无影响**。
> - 扩展清单（`php_config.h` 实测）：json pcre mbstring openssl curl zlib dom simplexml xml
>   xmlreader xmlwriter sqlite3 pdo_sqlite sodium iconv hash filter session ctype tokenizer
>   fileinfo posix sockets bcmath phar random reflection。**没有** gd / intl / mysql / zip 扩展
>   （libzip 只是给 phar 用的）。这正好覆盖 DsPlayer 的 `t4_demo` PHP 源（`curl_*`/`openssl_*`/
>   `mb_*`/`dom`/`simplexml`/`gzdecode`/`hash_*` 全在）。
> - 编译设置：`GCC_C_LANGUAGE_STANDARD = gnu17`（PHP 头文件要 C17 的 `bool`/`_Bool`），
>   `HEADER_SEARCH_PATHS` 加 `$(SRCROOT)/php/Include/**`，`LIBRARY_SEARCH_PATHS` 加
>   `$(SRCROOT)/php/Libraries/iphoneos`。
> - 许可：PHP License 3.01 + 各依赖（OpenSSL Apache-2.0 / curl MIT / libxml2 MIT / onig BSD /
>   sodium ISC / SQLite 公有领域 / libzip BSD / libiconv LGPL），分发时随包附许可文本。
>
> 下面 §1 的「未实测」内容保留作历史调研记录；以本段实测要点为准。

## 0. 先问三个问题（决定难度）

1. **有没有现成的 iOS/Apple 预编译产物？**（XCFramework / .a / xcframework release）
   - 有 → 走本仓模式，1-2 天
   - 没有 → 要自己在 CI 里交叉编译运行时源码（`./configure --host=aarch64-apple-ios`
     或 CMake toolchain），先评估能否顺利编过
2. **它的扩展（如 PHP 的 `openssl`、`pdo_sqlite`、`curl`）是不是必须动态加载？**
   - 必须 `dlopen` `.so` → 需走 §6 的 `.fwork`/framework 化（本仓已有脚本）
   - 能静态编进主库 → 更简单，只处理一个 framework
3. **它是否依赖系统不存在的 API**（`fork`/`exec`/`popen`/`dlopen` 任意外部库）？
   - 需要提前改源码或接受能力边界，写成探针里的已知限制

## 1. PHP 的几条具体线索（未实测）

- **PHP 官方不提供 iOS 构建**。`php-src` 能在 iOS 上交叉编译，但需要：`--host=aarch64-apple-ios`
  + `--disable-cli` + 去掉依赖不存在的库。**可行性必须先 Spike**（只编 `--disable-all`
  再逐个打开扩展）。
- 已有社区尝试：搜索 GitHub `php ios xcframework` / `PHP-Apple-support` 类项目
  （注意许可证——PHP 是 PHP License 3.01，可闭源分发但要注意署名）。
- 扩展需要静态编入（`--enable-openssl` 等）；PHP 的扩展加载是 `dlopen` 的
  （`extension=foo.so`），静态编进主库时（`--enable-foo=static` 形态）不会找文件。
- **`php.ini` 与 `sys_get_temp_dir()`**：iOS 无 `/tmp`，需在启动时设好运行参数
  （`-c <sandbox>/php.ini` 或 `php_embed` 里注入），并把 cwd 设到沙盒。
- **`php_embed` 嵌入**：`PHP_SAPI == "embed"`，用 `php_embed_init(argc, argv)` 启动，
  `zend_eval_string` 执行脚本，`php_embed_shutdown()` 结束。每次 eval 前要清空状态/重置；
  与 Node 一样不能多实例。
- 二进制体积会很大（PHP 内核 + openssl），需同样走 §7 裁剪（去掉 `tests/`、`pear/`、
  未用扩展源码）。

## 2. 结构映射（照本仓模板）

```
scripts/fetch_runtimes.sh        # + 下载 PHP 产物并校验 sha256（加到同一脚本或新脚本）
scripts/ios_libs_build.sh        # 若 PHP 需 libxml2/openssl 静态库，复用此脚本思路
lib/... 或 ios/Runner/RuntimeBridge.mm  # + 新增 runPhpProbe，调 php_embed_init/eval
ios/Runner/probe.php             # 探针脚本（打印 PHP_VERSION + 关键扩展 + 功能测试）
lib/main.dart                    # + 「运行 PHP」按钮（可以做成按钮数组按运行时生成）
ios/Runner.xcodeproj/project.pbxproj  # + 新 framework 的 FileRef / Embed / Frameworks 三处
app/runtime-lock/                # + php-requirements.lock（版本/URL/SHA256/扩展清单）
```

## 3. 桥接（RuntimeBridge.mm）照抄要点

```objc
// 新方法：+ (NSDictionary *)runPhpProbe;
// 1. 在 bundle 里定位 <sandbox>/php.ini 或内联配置
// 2. chdir(Documents)（PHP 相对路径/临时文件会用到）
// 3. 后台队列执行（Flutter 调用方已经在后台队列）
// 4. 输出捕获：同 Python，把 stdout/stderr 重定向到 Documents/php-probe.out
//    （PHP 写 stdout 是 libc stdout，可不走 fd 重定向而用 ob_start？—— embed SAPI 的
//     输出默认走 php_output 层，最稳的是注册 write 回调或捕获 zend 输出缓冲区，
//     需 Spike 确认）
// 5. 返回 {ok: 含 "PROBE_PHP_RESULT: PASS", output}
```

- 不要在主线程跑；PHP 初始化/执行在 `DispatchQueue.global`。
- 单实例 + 全局锁（同一时刻只允许一个 PHP 执行），和 Python 的 `gPythonLock` 一样。

## 4. 探针（probe.php）最低覆盖

- `PHP_VERSION` / `PHP_OS_FAMILY` / `PHP_SAPI`
- `extension_loaded('openssl')`、`pdo_sqlite` 等探针要用的扩展
- 各扩展最小功能：`hash('sha256',...)`、`json_encode/decode`、`openssl_encrypt`、
  `mb_substr`（如果编了 mbstring）
- 输出 `PROBE_PHP_RESULT: PASS|FAIL` 哨兵

## 5. 校验（verify）增加

- `python/lib` 之外新增的 php.ini / 扩展目录存在性
- 新增 framework 存在且是 arm64 Mach-O（`file` 检查）
- 探针脚本在 bundle 内

## 6. 若 PHP 扩展必须动态加载（`.fwork` 复用）

本仓 `install_framework()`（`scripts/build_python_runtime.py`）的规则是：
源 `.so` 路径相对 sys.path 根 → 点分模块名 → `Frameworks/<name>.framework/<name>` +
`.fwork`/`.origin`。**PHP 的扩展布局不能直接套**，需另写一套按 PHP 的扩展名规则
（`<ext>.so` → `Frameworks/php<ext>.framework/php<ext>` 等）并让 PHP 的 `dlopen` 路径
能找到——**建议先测静态编入**，动态加载放到二期。

## 7. 体积（必须做的）

- 裁剪 PHP 的 `tests/`、`sapi/` 里用不到的、`pear/`、未用扩展
- 静态库若重复（openssl 等）只保留一份
- `strip -x` + `zip -9`（沿用本仓 `assemble` 和 `package_ipa.sh` 的做法）
- 预期：PHP 核 + openssl 可能 +10~15MB（arm64），换 lite 思路不可能（PHP 没这选项），只能裁剪+去依赖

## 8. 风险清单（先想清楚再动手）

- **许可**：PHP License 3.01（可闭源/商用，须保留版权声明与 license 文件）；libxml2 MIT、
  OpenSSL Apache-2.0（注意配合既有 `_ssl` 的 OpenSSL 视角是否重复）
- **App Store 政策**：PHP 内嵌执行任意 PHP 代码与 Python/Node 同属「解释代码」，
  App Store 审核 2.5.2 风险与现项目一致；本仓定位是侧载/自签
- **多进程/exec**：PHP 的 `exec()`/`system()` 在 iOS 沙盒内不可用，需在探针/文档中列为限制
- **扩展缺失**：PHP 官方扩展大量依赖 `pdo_mysql`/`curl`/`intl`(ICU)，iOS 下每个都要决定
  静态编入还是砍掉。先确定探针要验哪几个
- **没有现成 XCFramework**：最大的不确定性是「php-src 能否在 macOS arm64 host 上顺利
  cross-compile 到 aarch64-apple-ios」——**第一步应该只做 `--disable-all` 最小构建 Spike**，
  跑通 `php_embed_init` 再逐步加扩展

## 9. 建议的落地区段

1. **Spike（1 次 CI）**：在 workflow 里加一个 `php-spike` job 或单独分支，`--disable-all`
   交叉编译最小 libphp，`file` 确认 arm64 Mach-O。
2. 套本仓桥接模板加 `php_embed_init` + `zend_eval_string("echo 'hi';")`。
3. 探针 + 扩展 + 裁剪 + 体积优化。
4. 发布 `v1.1.0` 或单独 release。
