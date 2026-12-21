#include "PhpBridge.h"

#include "php_embed.h"

#include <dispatch/dispatch.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#pragma mark - Output capture (thread-confined to the PHP pthread)

static char *g_output = NULL;
static size_t g_output_len = 0;
static size_t g_output_cap = 0;

static void append_output(const char *s, size_t n) {
  if (s == NULL || n == 0) {
    return;
  }
  if (g_output_len + n + 1 > g_output_cap) {
    size_t cap = g_output_cap ? g_output_cap : 8192;
    while (cap < g_output_len + n + 1) {
      cap *= 2;
    }
    char *p = (char *)realloc(g_output, cap);
    if (p == NULL) {
      return;
    }
    g_output = p;
    g_output_cap = cap;
  }
  memcpy(g_output + g_output_len, s, n);
  g_output_len += n;
  g_output[g_output_len] = '\0';
}

static size_t php_probe_ub_write(const char *str, size_t len) {
  append_output(str, len);
  return len;
}

static void php_probe_log_message(const char *message, int type) {
  (void)type;
  if (message != NULL) {
    append_output(message, strlen(message));
    append_output("\n", 1);
  }
}

#pragma mark - Stubs for the nativephp extension's host callbacks

// libphp.a bundles the nativephp extension, whose function table references
// these host symbols. The probe never calls them; empty stubs satisfy the
// linker.

const char *NativePHPCall(const char *name, const char *params) {
  (void)name;
  (void)params;
  return NULL;
}

int NativePHPCan(const char *name) {
  (void)name;
  return 0;
}

void NativeElement_PostTreeUpdate(void) {}
int NativeElement_RegisterRegion(void) { return 0; }
void NativeElement_UnregisterRegion(void) {}
int NativeUI_RegisterRegion(void) { return 0; }
void NativeUI_UnregisterRegion(void) {}

#pragma mark - Extra extensions (libphp_extras.a)

// The NativePHP libphp.a only carries PHP's default extension set (curl,
// openssl, mbstring, dom, sqlite3, ...). scripts/build_php_extras.py compiles
// the database/archive/etc. extensions into libphp_extras.a; hook
// php_register_internal_extensions_func (a global function pointer invoked by
// php_module_startup) so they land in the module registry alongside the
// built-ins and go through the normal dependency sort + MINIT/RINIT pipeline.

extern zend_module_entry mysqlnd_module_entry;
extern zend_module_entry mysqli_module_entry;
extern zend_module_entry pdo_mysql_module_entry;
extern zend_module_entry zip_module_entry;
extern zend_module_entry exif_module_entry;
extern zend_module_entry calendar_module_entry;
extern zend_module_entry php_ftp_module_entry;
extern zend_module_entry soap_module_entry;

static int php_register_builtin_and_extras(void) {
  if (php_register_internal_extensions() == FAILURE) {
    return FAILURE;
  }
  static zend_module_entry * const extras[] = {
      &mysqlnd_module_entry,
      &mysqli_module_entry,
      &pdo_mysql_module_entry,
      &zip_module_entry,
      &exif_module_entry,
      &calendar_module_entry,
      &php_ftp_module_entry,
      &soap_module_entry,
  };
  if (php_register_extensions(extras, (int)(sizeof(extras) / sizeof(extras[0]))) != SUCCESS) {
    return FAILURE;
  }
  return SUCCESS;
}

#pragma mark - Dedicated PHP pthread

static pthread_mutex_t g_run_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_t g_php_thread;
static int g_thread_started = 0;
static int g_init_state = 0; /* 0 = not yet, 1 = ready, -1 = failed */

static dispatch_semaphore_t g_work_sem = NULL;
static dispatch_semaphore_t g_done_sem = NULL;

static const char *g_job_script = NULL;
static const char *g_job_ini = NULL;
static char *g_job_output = NULL;
static int g_job_rc = 0;

static void *php_thread_main(void *arg) {
  (void)arg;

  if (g_job_ini != NULL) {
    setenv("PHPRC", g_job_ini, 1);
  }

  php_embed_module.ub_write = php_probe_ub_write;
  php_embed_module.log_message = php_probe_log_message;
  php_embed_module.php_ini_ignore = 0;
  php_embed_module.php_ini_ignore_cwd = 1;
  php_embed_module.phpinfo_as_text = 1;

  // Append the extra extensions (MySQL, zip, exif, calendar, ftp, soap) to
  // the built-in registration list; php_module_startup calls this pointer.
  php_register_internal_extensions_func = php_register_builtin_and_extras;

  if (php_embed_init(0, NULL) != SUCCESS) {
    g_init_state = -1;
    dispatch_semaphore_signal(g_done_sem);
    return NULL;
  }
  g_init_state = 1;
  dispatch_semaphore_signal(g_done_sem);

  while (1) {
    dispatch_semaphore_wait(g_work_sem, DISPATCH_TIME_FOREVER);
    if (g_job_script == NULL) {
      break;
    }

    g_output_len = 0;
    if (g_output != NULL) {
      g_output[0] = '\0';
    }

    int rc = 0;
    zend_first_try {
      zend_file_handle file_handle;
      zend_stream_init_filename(&file_handle, g_job_script);
      file_handle.primary_script = 1;
      php_execute_script(&file_handle);
    }
    zend_catch {
      rc = 1;
    }
    zend_end_try();

    free(g_job_output);
    g_job_output = strdup(g_output != NULL ? g_output : "");
    g_job_rc = rc;
    dispatch_semaphore_signal(g_done_sem);
  }

  php_embed_shutdown();
  return NULL;
}

int php_probe_run(const char *script_path, const char *ini_path, const char *out_path) {
  if (script_path == NULL || out_path == NULL) {
    return -1;
  }

  pthread_mutex_lock(&g_run_lock);

  if (!g_thread_started) {
    g_work_sem = dispatch_semaphore_create(0);
    g_done_sem = dispatch_semaphore_create(0);
    g_job_ini = ini_path;

    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
    pthread_attr_setstacksize(&attr, 8 * 1024 * 1024);
    int create_rc = pthread_create(&g_php_thread, &attr, php_thread_main, NULL);
    pthread_attr_destroy(&attr);
    if (create_rc != 0) {
      pthread_mutex_unlock(&g_run_lock);
      return -2;
    }

    dispatch_semaphore_wait(g_done_sem, DISPATCH_TIME_FOREVER);
    if (g_init_state != 1) {
      pthread_mutex_unlock(&g_run_lock);
      return -3;
    }
    g_thread_started = 1;
  }

  g_job_script = script_path;
  dispatch_semaphore_signal(g_work_sem);
  dispatch_semaphore_wait(g_done_sem, DISPATCH_TIME_FOREVER);

  int rc = g_job_rc;
  const char *text = g_job_output != NULL ? g_job_output : "";
  FILE *f = fopen(out_path, "w");
  if (f != NULL) {
    fwrite(text, 1, strlen(text), f);
    fclose(f);
  } else {
    rc = rc != 0 ? rc : -4;
  }

  pthread_mutex_unlock(&g_run_lock);
  return rc;
}
