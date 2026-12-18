'use strict';

// Minimal Node.js 24 embedded-runtime probe. Prints marker line consumed by
// the native bridge; PASS only when every check below succeeds.
const results = [];

function log(...args) {
  console.log(args.map((a) => String(a)).join(' '));
}

function check(name, fn) {
  try {
    const detail = fn();
    results.push(true);
    log('OK   ' + name + (detail ? ' - ' + String(detail) : ''));
  } catch (err) {
    results.push(false);
    log('FAIL ' + name + ' - ' + (err && err.message ? err.message : String(err)));
  }
}

log('hello world from Node.js ' + process.version + ' (mobile=' +
  (process.versions.mobile || 'n/a') + ', arch=' + process.arch +
  ', platform=' + process.platform + ')');

check('builtinModules', () => {
  const mods = require('module').builtinModules;
  for (const m of ['fs', 'path', 'url', 'crypto', 'stream', 'buffer', 'events', 'util', 'http', 'https', 'net', 'tls', 'dns', 'zlib']) {
    if (!mods.includes(m)) throw new Error('missing builtin ' + m);
  }
  return mods.length + ' builtins';
});

check('fs read/write', () => {
  const fs = require('fs');
  const path = require('path');
  const p = path.join(process.env.TMPDIR || process.cwd(), 'probe-node-' + process.pid + '.txt');
  fs.writeFileSync(p, 'hello-from-node');
  const got = fs.readFileSync(p, 'utf8');
  fs.unlinkSync(p);
  if (got !== 'hello-from-node') throw new Error('content mismatch');
  return p;
});

check('crypto sha256', () => {
  const h = require('crypto').createHash('sha256').update('abc').digest('hex');
  if (!h.startsWith('ba7816bf8f01cfea')) throw new Error('bad digest ' + h);
  return h.slice(0, 16);
});

check('zlib roundtrip', () => {
  const zlib = require('zlib');
  const b = zlib.gzipSync(Buffer.from('hello'));
  if (zlib.gunzipSync(b).toString() !== 'hello') throw new Error('roundtrip mismatch');
  return b.length + ' bytes';
});

check('url parse', () => {
  const u = new URL('https://example.com/path?q=1');
  if (u.hostname !== 'example.com' || u.searchParams.get('q') !== '1') throw new Error('bad parse');
  return u.href;
});

const failed = results.filter((r) => !r).length;
log('PROBE_NODE_RESULT: ' + (failed === 0 ? 'PASS' : 'FAIL'));
