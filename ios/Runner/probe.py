"""Minimal CPython 3.12 embedded-runtime probe.

Prints a marker line consumed by the native bridge; PASS only when every
required third-party dependency imports and a tiny functional check passes.
"""

import importlib.metadata
import platform
import sys
import traceback

results = []


def log(*parts):
    print(" ".join(str(p) for p in parts), flush=True)


def check(name, fn):
    try:
        detail = fn()
        results.append(True)
        log("OK   %s%s" % (name, (" - " + str(detail)) if detail else ""))
    except Exception:
        results.append(False)
        log("FAIL %s" % name)
        traceback.print_exc(file=sys.stdout)


log("hello world from Python %s (%s, %s)" % (
    platform.python_version(),
    platform.system(),
    getattr(sys.implementation, "_multiarch", "?"),
))
log("sys.executable=%r" % sys.executable)
log("sys.prefix=%r" % sys.prefix)
log("multiarch=%r platform=%r" % (getattr(sys.implementation, "_multiarch", "?"), sys.platform))


def dep_version(dist):
    try:
        return importlib.metadata.version(dist)
    except Exception as exc:  # pragma: no cover - diagnostic only
        return "unknown (%s)" % exc


check("import requests", lambda: dep_version("requests"))


def _lxml():
    from lxml import etree
    root = etree.fromstring(b"<a><b>1</b><b>2</b></a>")
    vals = root.xpath("//b/text()")
    if vals != ["1", "2"]:
        raise AssertionError("xpath result %r" % (vals,))
    return dep_version("lxml") + " / " + etree.LXML_VERSION.__str__() if hasattr(etree, "LXML_VERSION") else dep_version("lxml")


check("import lxml", _lxml)


def _crypto():
    from Crypto.Cipher import AES
    from Crypto.Hash import SHA256
    key = bytes(range(16))
    iv = bytes(16)
    pt = b"hello world 1234"
    ct = AES.new(key, AES.MODE_CBC, iv=iv).encrypt(pt)
    if AES.new(key, AES.MODE_CBC, iv=iv).decrypt(ct) != pt:
        raise AssertionError("AES roundtrip mismatch")
    if not SHA256.new(b"abc").hexdigest().startswith("ba7816bf"):
        raise AssertionError("SHA256 vector mismatch")
    return dep_version("pycryptodome")


check("import pycryptodome", _crypto)


def _pyquery():
    from pyquery import PyQuery as pq
    d = pq("<div><p class='x'>hi</p></div>")
    if d(".x").text() != "hi":
        raise AssertionError("pyquery selector failed")
    return dep_version("pyquery")


check("import pyquery", _pyquery)


def _bs4():
    from bs4 import BeautifulSoup
    if BeautifulSoup("<p>hi</p>", "html.parser").p.text != "hi":
        raise AssertionError("bs4 parse failed")
    return dep_version("beautifulsoup4")


check("import beautifulsoup4", _bs4)


def _jsonpath():
    import jsonpath
    data = {"a": {"b": [{"c": 1}, {"c": 2}]}}
    got = jsonpath.jsonpath(data, "$.a.b[*].c")
    if got != [1, 2]:
        raise AssertionError("jsonpath result %r" % (got,))
    return dep_version("jsonpath")


check("import jsonpath", _jsonpath)


def _json5():
    import json5
    got = json5.loads("{a: 1, /*c*/ b: 'x'}")
    if got != {"a": 1, "b": "x"}:
        raise AssertionError("json5 result %r" % (got,))
    return dep_version("json5")


check("import json5", _json5)


def _jinja2():
    from jinja2 import Template
    if Template("Hello {{ name }}!").render(name="World") != "Hello World!":
        raise AssertionError("jinja2 render failed")
    return dep_version("jinja2")


check("import jinja2", _jinja2)


def _markupsafe():
    import markupsafe
    if markupsafe.escape("<x>") != "&lt;x&gt;":
        raise AssertionError("markupsafe escape failed")
    from markupsafe import _speedups  # noqa: F401
    return dep_version("markupsafe") + " (native speedups loaded)"


check("import markupsafe", _markupsafe)


def _cachetools():
    from cachetools import LRUCache
    c = LRUCache(maxsize=2)
    c["a"] = 1
    c["b"] = 2
    c["c"] = 3
    if "a" in c or c["c"] != 3:
        raise AssertionError("LRUCache eviction failed")
    return dep_version("cachetools")


check("import cachetools", _cachetools)

failed = len(results) - sum(1 for r in results if r)
log("PROBE_PYTHON_RESULT: " + ("PASS" if failed == 0 else "FAIL"))
