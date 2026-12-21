#import "RuntimeBridge.h"

#import <Foundation/Foundation.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

// Headers resolved through HEADER_SEARCH_PATHS pointing at the embedded
// XCFramework slice headers (see ios/Runner.xcodeproj/project.pbxproj).
#include "Python.h"
#import "NodeMobile.h"
#include "PhpBridge.h"

static NSString *RBReadFile(NSString *path) {
  NSData *data = [NSData dataWithContentsOfFile:path];
  if (data == nil) {
    return @"";
  }
  NSString *s = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
  return s ?: @"";
}

static NSString *RBDocumentsDir(void) {
  NSArray<NSString *> *dirs =
      NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES);
  return dirs.firstObject ?: NSTemporaryDirectory();
}

static NSString *RBPythonStringLiteral(NSString *value) {
  NSMutableString *s = [NSMutableString stringWithString:@"'"];
  for (NSUInteger i = 0; i < value.length; i++) {
    unichar c = [value characterAtIndex:i];
    if (c == '\\' || c == '\'') {
      [s appendFormat:@"\\%C", c];
    } else if (c == '\n') {
      [s appendString:@"\\n"];
    } else {
      [s appendFormat:@"%C", c];
    }
  }
  [s appendString:@"'"];
  return s;
}

#pragma mark - Node.js 24

static NSDictionary *gNodeCachedResult = nil;
static BOOL gNodeStarted = NO;

@implementation RuntimeBridge

+ (NSDictionary *)runNodeProbe {
  @synchronized(self) {
    if (gNodeCachedResult != nil) {
      return gNodeCachedResult;
    }
    if (gNodeStarted) {
      return @{@"ok": @NO, @"output": @"node runtime already started in this process"};
    }
    gNodeStarted = YES;

    NSString *script = [[NSBundle mainBundle] pathForResource:@"probe" ofType:@"js"];
    if (script == nil) {
      gNodeCachedResult = @{@"ok": @NO, @"output": @"probe.js not found in app bundle"};
      return gNodeCachedResult;
    }

    NSString *docs = RBDocumentsDir();
    NSString *outPath = [docs stringByAppendingPathComponent:@"node-probe.out"];
    [[NSFileManager defaultManager] removeItemAtPath:outPath error:nil];

    // Node inherits the process cwd; give it the sandbox Documents directory.
    chdir([docs UTF8String]);

    // Capture stdout/stderr through fd redirection (same approach as
    // nodejs-mobile's own iOS test harness).
    fflush(stdout);
    fflush(stderr);
    int savedOut = dup(STDOUT_FILENO);
    int savedErr = dup(STDERR_FILENO);
    FILE *redirected = freopen([outPath UTF8String], "w+", stdout);
    if (redirected != NULL) {
      setvbuf(stdout, NULL, _IONBF, 0);
      dup2(STDOUT_FILENO, STDERR_FILENO);
      setvbuf(stderr, NULL, _IONBF, 0);
    }

    // node's libuv requires argv strings in one contiguous allocation.
    NSArray<NSString *> *args = @[ @"node", script ];
    size_t total = 0;
    for (NSString *arg in args) {
      total += strlen([arg UTF8String]) + 1;
    }
    char *buffer = (char *)calloc(total, sizeof(char));
    char **argv = (char **)calloc(args.count, sizeof(char *));
    char *cursor = buffer;
    for (NSUInteger i = 0; i < args.count; i++) {
      const char *s = [args[i] UTF8String];
      strncpy(cursor, s, strlen(s) + 1);
      argv[i] = cursor;
      cursor += strlen(s) + 1;
    }

    int exitCode = node_start((int)args.count, argv);
    fflush(stdout);
    fflush(stderr);
    free(argv);
    free(buffer);

    if (savedOut >= 0) {
      dup2(savedOut, STDOUT_FILENO);
      close(savedOut);
    }
    if (savedErr >= 0) {
      dup2(savedErr, STDERR_FILENO);
      close(savedErr);
    }

    NSString *out = RBReadFile(outPath);
    BOOL ok = exitCode == 0 && [out rangeOfString:@"PROBE_NODE_RESULT: PASS"].location != NSNotFound;
    if (out.length == 0) {
      out = [NSString stringWithFormat:@"(no output captured; node_start returned %d)", exitCode];
    } else if (!ok) {
      out = [out stringByAppendingFormat:@"\n(node_start returned %d)", exitCode];
    }

    gNodeCachedResult = @{@"ok": @(ok), @"output": out};
    return gNodeCachedResult;
  }
}

#pragma mark - CPython 3.12

static BOOL gPythonReady = NO;
static NSRecursiveLock *gPythonLock = nil;

static BOOL RBInitPython(NSString **errorOut) {
  if (gPythonReady) {
    return YES;
  }

  setenv("LANG", "en_US.UTF-8", 1);

  PyPreConfig preconfig;
  PyConfig config;
  PyPreConfig_InitIsolatedConfig(&preconfig);
  PyConfig_InitIsolatedConfig(&config);

  preconfig.utf8_mode = 1;
  preconfig.configure_locale = 1;

  config.parse_argv = 0;
  config.write_bytecode = 0;
  config.buffered_stdio = 0;
  config.install_signal_handlers = 1;

  NSString *resource = [[NSBundle mainBundle] resourcePath];
  NSString *pythonHome = [resource stringByAppendingPathComponent:@"python"];

  PyStatus status = Py_PreInitialize(&preconfig);
  if (PyStatus_Exception(status)) {
    if (errorOut) {
      *errorOut = [NSString stringWithFormat:@"Py_PreInitialize: %s", status.err_msg ?: "unknown"];
    }
    PyConfig_Clear(&config);
    return NO;
  }

  status = PyConfig_SetBytesString(&config, &config.home, [pythonHome UTF8String]);
  if (PyStatus_Exception(status)) {
    if (errorOut) {
      *errorOut = [NSString stringWithFormat:@"set home: %s", status.err_msg ?: "unknown"];
    }
    PyConfig_Clear(&config);
    return NO;
  }

  NSString *executable = [[NSBundle mainBundle] executablePath];
  if (executable != nil) {
    status = PyConfig_SetBytesString(&config, &config.executable, [executable UTF8String]);
    if (PyStatus_Exception(status)) {
      if (errorOut) {
        *errorOut = [NSString stringWithFormat:@"set executable: %s", status.err_msg ?: "unknown"];
      }
      PyConfig_Clear(&config);
      return NO;
    }
  }

  config.module_search_paths_set = 1;
  NSArray<NSString *> *searchPaths = @[
    [pythonHome stringByAppendingPathComponent:@"lib/python3.12"],
    [pythonHome stringByAppendingPathComponent:@"lib/python3.12/lib-dynload"],
    [pythonHome stringByAppendingPathComponent:@"lib/python3.12/site-packages"],
  ];
  for (NSString *path in searchPaths) {
    wchar_t *wide = Py_DecodeLocale([path UTF8String], NULL);
    if (wide == NULL) {
      continue;
    }
    status = PyWideStringList_Append(&config.module_search_paths, wide);
    PyMem_RawFree(wide);
    if (PyStatus_Exception(status)) {
      if (errorOut) {
        *errorOut = [NSString stringWithFormat:@"append search path: %s", status.err_msg ?: "unknown"];
      }
      PyConfig_Clear(&config);
      return NO;
    }
  }

  status = Py_InitializeFromConfig(&config);
  if (PyStatus_Exception(status)) {
    if (errorOut) {
      *errorOut = [NSString stringWithFormat:@"Py_InitializeFromConfig: %s", status.err_msg ?: "unknown"];
    }
    PyConfig_Clear(&config);
    return NO;
  }
  PyConfig_Clear(&config);

  // Release the GIL held by the initializing thread; later probe runs acquire
  // it through PyGILState_Ensure from whichever worker thread calls us.
  PyEval_SaveThread();
  gPythonReady = YES;
  return YES;
}

+ (NSDictionary *)runPythonProbe {
  static dispatch_once_t onceToken;
  dispatch_once(&onceToken, ^{
    gPythonLock = [[NSRecursiveLock alloc] init];
  });
  [gPythonLock lock];
  @try {
    NSString *error = nil;
    if (!RBInitPython(&error)) {
      return @{
        @"ok": @NO,
        @"output": [NSString stringWithFormat:@"python initialization failed: %@", error ?: @"unknown error"],
      };
    }

    NSString *script = [[NSBundle mainBundle] pathForResource:@"probe" ofType:@"py"];
    if (script == nil) {
      return @{@"ok": @NO, @"output": @"probe.py not found in app bundle"};
    }
    NSError *readError = nil;
    NSString *code = [NSString stringWithContentsOfFile:script
                                              encoding:NSUTF8StringEncoding
                                                 error:&readError];
    if (code == nil) {
      return @{
        @"ok": @NO,
        @"output": [NSString stringWithFormat:@"cannot read probe.py: %@", readError ?: @"unknown"],
      };
    }

    NSString *docs = RBDocumentsDir();
    NSString *outPath = [docs stringByAppendingPathComponent:@"python-probe.out"];
    [[NSFileManager defaultManager] removeItemAtPath:outPath error:nil];

    PyGILState_STATE gil = PyGILState_Ensure();

    NSString *redirect = [NSString stringWithFormat:
        @"import sys\n"
         "try:\n"
         "    _probe_out = open(%@, 'w', encoding='utf-8', buffering=1)\n"
         "    _probe_orig_out, _probe_orig_err = sys.stdout, sys.stderr\n"
         "    sys.stdout = _probe_out\n"
         "    sys.stderr = _probe_out\n"
         "except Exception:\n"
         "    pass\n",
        RBPythonStringLiteral(outPath)];
    PyRun_SimpleString([redirect UTF8String]);

    PyObject *mainModule = PyImport_AddModule("__main__");
    PyObject *globals = mainModule ? PyModule_GetDict(mainModule) : NULL;
    int runResult = -1;
    if (globals != NULL) {
      PyObject *resultObj = PyRun_StringFlags([code UTF8String], Py_file_input, globals, globals, NULL);
      if (resultObj == NULL) {
        PyErr_Print();
        runResult = 1;
      } else {
        Py_DECREF(resultObj);
        runResult = 0;
      }
    }

    PyRun_SimpleString(
        "try:\n"
        "    sys.stdout.flush()\n"
        "    if '_probe_out' in globals():\n"
        "        _probe_out.close()\n"
        "        sys.stdout = _probe_orig_out\n"
        "        sys.stderr = _probe_orig_err\n"
        "except Exception:\n"
        "    pass\n");

    PyGILState_Release(gil);

    NSString *out = RBReadFile(outPath);
    BOOL ok = runResult == 0 && [out rangeOfString:@"PROBE_PYTHON_RESULT: PASS"].location != NSNotFound;
    if (out.length == 0) {
      out = [NSString stringWithFormat:@"(no output captured; run result %d)", runResult];
    }
    return @{@"ok": @(ok), @"output": out};
  } @finally {
    [gPythonLock unlock];
  }
}

#pragma mark - PHP 8.3

+ (NSDictionary *)runPhpProbe {
  NSString *script = [[NSBundle mainBundle] pathForResource:@"probe" ofType:@"php"];
  if (script == nil) {
    return @{@"ok": @NO, @"output": @"probe.php not found in app bundle"};
  }

  NSString *docs = RBDocumentsDir();
  NSString *outPath = [docs stringByAppendingPathComponent:@"php-probe.out"];
  [[NSFileManager defaultManager] removeItemAtPath:outPath error:nil];

  // php.ini lives next to the probe output; writable paths (session/tmp) point
  // into the sandbox Documents dir since iOS has no /tmp.
  //
  // Every extension this build carries is enabled by default here, so callers
  // get a working database/archive stack without writing their own ini:
  //   - mysqlnd / mysqli / pdo_mysql (MySQL + MariaDB, TLS via OpenSSL)
  //   - sqlite3 / pdo_sqlite
  //   - zip (ZipArchive), exif, calendar, ftp (+FTPS), soap, curl, openssl,
  //     mbstring, dom/simplexml/xmlreader/xmlwriter, zlib, sodium, iconv
  //   - opcache (compiled into libphp.a, registered as a zend extension)
  NSString *iniPath = [docs stringByAppendingPathComponent:@"php-probe.ini"];
  NSString *ini = [NSString stringWithFormat:
      @"display_errors=1\nerror_reporting=E_ALL\n"
       "memory_limit=128M\nmax_execution_time=0\n"
       "variables_order=EGPCS\nrequest_order=GP\n"
       "date.timezone=UTC\n"
       "sys_temp_dir=%@\nsession.save_path=%@\nupload_tmp_dir=%@\n"
       // database drivers
       "mysqli.default_port=3306\n"
       "pdo_mysql.default_socket=\n"
       "mysqlnd.net_read_timeout=30\n"
       // image / archive extensions
       "exif.encode_unicode=UTF-8\nexif.decode_jis=JIS\n"
       // opcache (shared memory only; JIT is unavailable on iOS)
       "opcache.enable=1\nopcache.enable_cli=1\n"
       "opcache.memory_consumption=128\nopcache.interned_strings_buffer=16\n"
       "opcache.max_accelerated_files=4000\n"
       "opcache.validate_timestamps=1\nopcache.revalidate_freq=0\n"
       "opcache.jit=disable\nopcache.jit_buffer_size=0\n",
      docs, docs, docs];
  [ini writeToFile:iniPath atomically:YES encoding:NSUTF8StringEncoding error:nil];

  // OpenSSL 3 needs a config file for key generation (openssl_pkey_new);
  // there is no system openssl.cnf on iOS, so ship a minimal one in Documents
  // and point OPENSSL_CONF at it.
  NSString *opensslConf = [docs stringByAppendingPathComponent:@"openssl-probe.cnf"];
  NSString *conf = @"[req]\ndistinguished_name = req_distinguished_name\n[req_distinguished_name]\n";
  [conf writeToFile:opensslConf atomically:YES encoding:NSUTF8StringEncoding error:nil];
  setenv("OPENSSL_CONF", opensslConf.UTF8String, 1);

  // The probe writes temp files via getcwd(); point the process cwd at the
  // sandbox Documents dir (iOS has no writable "/").
  chdir(docs.UTF8String);

  int rc = php_probe_run(script.UTF8String, iniPath.UTF8String, outPath.UTF8String);
  if (rc == -3) {
    return @{@"ok": @NO, @"output": @"php_embed_init failed (see device console for PHP diagnostics)"};
  } else if (rc == -2) {
    return @{@"ok": @NO, @"output": @"failed to start PHP pthread"};
  }

  NSString *out = RBReadFile(outPath);
  BOOL ok = rc == 0 && [out rangeOfString:@"PROBE_PHP_RESULT: PASS"].location != NSNotFound;
  if (out.length == 0) {
    out = [NSString stringWithFormat:@"(no output captured; php_probe_run returned %d)", rc];
  } else if (!ok) {
    out = [out stringByAppendingFormat:@"\n(php_probe_run returned %d)", rc];
  }
  return @{@"ok": @(ok), @"output": out};
}

@end
