<?php
/**
 * Minimal PHP 8.3 embedded-runtime probe (php_embed SAPI).
 *
 * Prints a marker line consumed by the native bridge; PASS only when every
 * extension and functional check below succeeds. No network access: curl is
 * verified through curl_version() only, so the probe is deterministic offline.
 */

$results = [];

function plog(string $line): void {
    echo $line, "\n";
}

function check(string $name, callable $fn): void {
    global $results;
    try {
        $detail = $fn();
        $results[] = true;
        plog('OK   ' . $name . ($detail !== null && $detail !== '' ? ' - ' . $detail : ''));
    } catch (Throwable $e) {
        $results[] = false;
        plog('FAIL ' . $name . ' - ' . $e->getMessage());
    }
}

plog('hello world from PHP ' . PHP_VERSION . ' (sapi=' . PHP_SAPI . ', os=' . PHP_OS_FAMILY . ', arch=' . php_uname('m') . ')');
plog('PHP_INT_SIZE=' . PHP_INT_SIZE . ' ZTS=' . (defined('ZEND_THREAD_SAFE') && ZEND_THREAD_SAFE ? '1' : '0'));

$requiredExtensions = [
    'json', 'pcre', 'mbstring', 'openssl', 'curl', 'zlib',
    'dom', 'simplexml', 'xml', 'xmlreader', 'xmlwriter',
    'sqlite3', 'pdo_sqlite', 'sodium', 'iconv', 'hash',
    'filter', 'session', 'ctype', 'tokenizer', 'fileinfo',
    'posix', 'sockets', 'bcmath', 'phar', 'reflection',
    'mysqlnd', 'mysqli', 'pdo_mysql', 'zip', 'exif', 'calendar', 'ftp', 'soap',
];

check('extensions loaded', function () use ($requiredExtensions) {
    $missing = [];
    foreach ($requiredExtensions as $ext) {
        if (!extension_loaded($ext)) {
            $missing[] = $ext;
        }
    }
    if ($missing) {
        throw new RuntimeException('missing: ' . implode(', ', $missing));
    }
    return count($requiredExtensions) . ' extensions';
});

check('json roundtrip', function () {
    $data = ['a' => ['b' => [1, 2, 3]], 'text' => '中文'];
    $enc = json_encode($data, JSON_UNESCAPED_UNICODE);
    $dec = json_decode($enc, true);
    if ($dec !== $data) {
        throw new RuntimeException('json roundtrip mismatch');
    }
    return strlen($enc) . ' bytes';
});

check('pcre', function () {
    if (!preg_match('/\d+/u', 'abc123def', $m) || $m[0] !== '123') {
        throw new RuntimeException('preg_match failed');
    }
    if (preg_replace('/\s+/u', ' ', "a\n b") !== 'a b') {
        throw new RuntimeException('preg_replace failed');
    }
    return PCRE_VERSION;
});

check('mbstring', function () {
    $gbk = mb_convert_encoding('中文测试', 'GBK', 'UTF-8');
    $utf8 = mb_convert_encoding($gbk, 'UTF-8', 'GBK');
    if ($utf8 !== '中文测试') {
        throw new RuntimeException('GBK roundtrip mismatch');
    }
    if (mb_strlen('中文测试') !== 4 || mb_substr('中文测试', 1, 2) !== '文测') {
        throw new RuntimeException('mb_strlen/mb_substr mismatch');
    }
    if (mb_ord('中') !== 0x4E2D) {
        throw new RuntimeException('mb_ord mismatch');
    }
    return mb_internal_encoding() . ' / ' . (mb_detect_encoding("中文", 'UTF-8', true) ?: '?');
});

check('openssl AES + RSA', function () {
    $key = random_bytes(32);
    $iv = random_bytes(16);
    $pt = 'hello world 1234';
    $ct = openssl_encrypt($pt, 'AES-256-CBC', $key, OPENSSL_RAW_DATA, $iv);
    if ($ct === false) {
        throw new RuntimeException('openssl_encrypt failed');
    }
    $back = openssl_decrypt($ct, 'AES-256-CBC', $key, OPENSSL_RAW_DATA, $iv);
    if ($back !== $pt) {
        throw new RuntimeException('AES roundtrip mismatch');
    }
    $res = openssl_pkey_new(['private_key_bits' => 1024, 'private_key_type' => OPENSSL_KEYTYPE_RSA]);
    if (!$res) {
        throw new RuntimeException('openssl_pkey_new failed');
    }
    $det = openssl_pkey_get_details($res);
    $sig = '';
    if (!openssl_sign('data', $sig, $res, OPENSSL_ALGO_SHA256)) {
        throw new RuntimeException('openssl_sign failed');
    }
    if (!openssl_verify('data', $sig, $det['key'], OPENSSL_ALGO_SHA256)) {
        throw new RuntimeException('openssl_verify failed');
    }
    return OPENSSL_VERSION_TEXT;
});

check('curl', function () {
    if (!function_exists('curl_init')) {
        throw new RuntimeException('curl_init missing');
    }
    $v = curl_version();
    if (!is_array($v) || !isset($v['version'])) {
        throw new RuntimeException('curl_version failed');
    }
    return $v['version'] . ' / ssl=' . ($v['ssl_version'] ?? 'n/a');
});

check('zlib roundtrip', function () {
    $raw = str_repeat('hello-php-ios ', 100);
    $gz = gzencode($raw, 6);
    if ($gz === false) {
        throw new RuntimeException('gzencode failed');
    }
    $back = gzdecode($gz);
    if ($back !== $raw) {
        throw new RuntimeException('gzdecode mismatch');
    }
    return strlen($gz) . ' compressed bytes';
});

check('hash + random_bytes', function () {
    $h = hash('sha256', 'abc');
    if (strpos($h, 'ba7816bf8f01cfea') !== 0) {
        throw new RuntimeException('sha256 vector mismatch');
    }
    if (strlen(random_bytes(32)) !== 32) {
        throw new RuntimeException('random_bytes length mismatch');
    }
    return substr($h, 0, 16);
});

check('dom + xpath', function () {
    $html = '<div><p class="x">hi</p><p class="y">there</p></div>';
    $doc = new DOMDocument();
    $old = libxml_use_internal_errors(true);
    $doc->loadHTML('<?xml encoding="UTF-8">' . $html);
    libxml_clear_errors();
    libxml_use_internal_errors($old);
    $xp = new DOMXPath($doc);
    $nodes = $xp->query('//p[@class="y"]');
    if (!$nodes || $nodes->length !== 1 || trim($nodes->item(0)->textContent) !== 'there') {
        throw new RuntimeException('xpath query mismatch');
    }
    return 'libxml ' . LIBXML_DOTTED_VERSION;
});

check('simplexml + xmlreader', function () {
    $xml = '<root><item id="1">a</item><item id="2">b</item></root>';
    $sx = simplexml_load_string($xml);
    if ($sx === false || (string)$sx->item[1] !== 'b') {
        throw new RuntimeException('simplexml mismatch');
    }
    $reader = new XMLReader();
    if (!$reader->XML($xml)) {
        throw new RuntimeException('XMLReader init failed');
    }
    $count = 0;
    while ($reader->read()) {
        if ($reader->nodeType === XMLReader::ELEMENT && $reader->name === 'item') {
            $count++;
        }
    }
    $reader->close();
    if ($count !== 2) {
        throw new RuntimeException('xmlreader count ' . $count);
    }
    return 'ok';
});

check('sqlite3 in-memory', function () {
    $db = new SQLite3(':memory:');
    $db->exec('CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)');
    $stmt = $db->prepare('INSERT INTO t (id, name) VALUES (:id, :name)');
    $stmt->bindValue(':id', 1, SQLITE3_INTEGER);
    $stmt->bindValue(':name', '中文', SQLITE3_TEXT);
    $stmt->execute();
    $res = $db->querySingle('SELECT name FROM t WHERE id = 1');
    $db->close();
    if ($res !== '中文') {
        throw new RuntimeException('sqlite3 readback mismatch: ' . var_export($res, true));
    }
    return SQLite3::version()['versionString'];
});

check('pdo_sqlite in-memory', function () {
    $pdo = new PDO('sqlite::memory:');
    $pdo->exec('CREATE TABLE t (v TEXT)');
    $pdo->exec("INSERT INTO t VALUES ('ok')");
    $v = $pdo->query('SELECT v FROM t')->fetchColumn();
    if ($v !== 'ok') {
        throw new RuntimeException('pdo mismatch');
    }
    return 'ok';
});

check('mysql drivers', function () {
    if (!function_exists('mysqli_init')) {
        throw new RuntimeException('mysqli_init missing');
    }
    $drivers = PDO::getAvailableDrivers();
    if (!in_array('mysql', $drivers, true)) {
        throw new RuntimeException('pdo mysql driver missing: ' . implode(',', $drivers));
    }
    // Reachability probe only: the sandbox has no MySQL server, so a real
    // connection attempt must fail with a network error rather than crash or
    // report the driver missing. 127.0.0.1:1 is closed -> connect errno set.
    mysqli_report(MYSQLI_REPORT_OFF);
    $errno = 0;
    $link = mysqli_init();
    if (!$link) {
        throw new RuntimeException('mysqli_init returned false');
    }
    if (!@$link->real_connect('127.0.0.1', 'u', 'p', '', 1)) {
        $errno = mysqli_connect_errno();
        if ($errno === 0) {
            throw new RuntimeException('failed connect without errno');
        }
    }
    return 'mysqlnd=' . (extension_loaded('mysqlnd') ? 'yes' : 'no')
        . ' pdo_drivers=' . implode(',', $drivers) . ' connect_errno=' . $errno;
});

check('zip roundtrip', function () {
    if (!class_exists('ZipArchive')) {
        throw new RuntimeException('ZipArchive missing');
    }
    $path = getcwd() . '/php-probe-' . getmypid() . '.zip';
    @unlink($path);
    $zip = new ZipArchive();
    if ($zip->open($path, ZipArchive::CREATE | ZipArchive::OVERWRITE) !== true) {
        throw new RuntimeException('open failed');
    }
    $zip->addFromString('a.txt', 'hello-zip');
    $zip->close();
    $zip2 = new ZipArchive();
    if ($zip2->open($path) !== true) {
        throw new RuntimeException('reopen failed');
    }
    $got = $zip2->getFromName('a.txt');
    $zip2->close();
    @unlink($path);
    if ($got !== 'hello-zip') {
        throw new RuntimeException('zip content mismatch: ' . var_export($got, true));
    }
    return 'libzip ' . (function_exists('zip_libzip_version') ? zip_libzip_version() : '?');
});

check('exif + calendar', function () {
    if (!function_exists('exif_imagetype') || !function_exists('exif_read_data')) {
        throw new RuntimeException('exif functions missing');
    }
    // Minimal 1x1 GIF header for exif_imagetype.
    $gif = 'GIF89a' . "\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;";
    $path = getcwd() . '/php-probe-' . getmypid() . '.gif';
    file_put_contents($path, $gif);
    $type = @exif_imagetype($path);
    @unlink($path);
    if ($type !== IMAGETYPE_GIF) {
        throw new RuntimeException('exif_imagetype mismatch: ' . var_export($type, true));
    }
    if (!function_exists('easter_date') || !function_exists('cal_days_in_month')) {
        throw new RuntimeException('calendar functions missing');
    }
    $days = cal_days_in_month(CAL_GREGORIAN, 2, 2024);
    if ($days !== 29) {
        throw new RuntimeException('cal_days_in_month mismatch: ' . $days);
    }
    return 'ok';
});

check('ftp + soap', function () {
    if (!function_exists('ftp_connect') || !function_exists('ftp_ssl_connect')) {
        throw new RuntimeException('ftp functions missing');
    }
    if (!class_exists('SoapClient') || !class_exists('SoapServer')) {
        throw new RuntimeException('soap classes missing');
    }
    return 'ok';
});

check('opcache enabled', function () {
    $info = opcache_get_status(false);
    if (!is_array($info)) {
        throw new RuntimeException('opcache_get_status failed');
    }
    if (empty($info['opcache_enabled'])) {
        throw new RuntimeException('opcache is not enabled by default');
    }
    return 'used=' . ($info['memory_usage']['used_memory'] ?? 0) . 'B';
});

check('sodium', function () {
    if (!function_exists('sodium_crypto_secretbox')) {
        throw new RuntimeException('sodium function missing');
    }
    $key = sodium_crypto_secretbox_keygen();
    $nonce = random_bytes(SODIUM_CRYPTO_SECRETBOX_NONCEBYTES);
    $ct = sodium_crypto_secretbox('secret', $nonce, $key);
    $pt = sodium_crypto_secretbox_open($ct, $nonce, $key);
    if ($pt !== 'secret') {
        throw new RuntimeException('secretbox roundtrip mismatch');
    }
    return defined('SODIUM_LIBRARY_VERSION') ? SODIUM_LIBRARY_VERSION : 'ok';
});

check('iconv + base64', function () {
    $gbk = iconv('UTF-8', 'GBK', '中文');
    $back = iconv('GBK', 'UTF-8', $gbk);
    if ($back !== '中文') {
        throw new RuntimeException('iconv roundtrip mismatch');
    }
    if (base64_decode(base64_encode('abc')) !== 'abc') {
        throw new RuntimeException('base64 mismatch');
    }
    return ICONV_VERSION;
});

check('file write/read', function () {
    $path = getcwd() . '/php-probe-test-' . getmypid() . '.txt';
    if (file_put_contents($path, 'hello-from-php') === false) {
        throw new RuntimeException('write failed: ' . $path);
    }
    $got = file_get_contents($path);
    unlink($path);
    if ($got !== 'hello-from-php') {
        throw new RuntimeException('readback mismatch');
    }
    return $path;
});

check('ini_set / sys_get_temp_dir', function () {
    ini_set('memory_limit', '128M');
    ini_set('display_errors', '0');
    return 'temp=' . sys_get_temp_dir();
});

$failed = count($results) - count(array_filter($results));
plog('PROBE_PHP_RESULT: ' . ($failed === 0 ? 'PASS' : 'FAIL'));
