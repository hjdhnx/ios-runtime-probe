#ifndef PhpBridge_h
#define PhpBridge_h

#ifdef __cplusplus
extern "C" {
#endif

/// Runs a PHP script once inside the embedded PHP 8.3 runtime.
///
/// PHP runs on its own dedicated pthread (the build is ZTS and TSRM state is
/// thread-local, so php_embed_init and every later call must share a thread).
/// Output (ub_write + error log) is written to `out_path`.
///
/// Returns 0 when the script ran to completion, nonzero on init failure or
/// Zend bailout (fatal error / exit).
int php_probe_run(const char *script_path, const char *ini_path, const char *out_path);

#ifdef __cplusplus
}
#endif

#endif /* PhpBridge_h */
