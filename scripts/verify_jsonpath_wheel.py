#!/usr/bin/env python3
"""Verify the local jsonpath 0.82.2 wheel before it is unpacked into the app.

Checks (per task requirements):
  * file SHA256
  * wheel filename / declared version
  * METADATA Name / Version
  * internal module path
  * actual import name and a typical expression result
"""

from __future__ import annotations

import hashlib
import json
import sys
import types
import zipfile
from pathlib import Path

EXPECTED_SHA256 = "d6aaeb2dae6535fc416b4782e557b97114058c9939acc9c40734adf7ae78db36"
EXPECTED_FILENAME = "jsonpath-0.82.2-py3-none-any.whl"
EXPECTED_NAME = "jsonpath"
EXPECTED_VERSION = "0.82.2"


def fail(msg: str) -> None:
    print(f"jsonpath wheel verification FAILED: {msg}", file=sys.stderr)
    sys.exit(1)


def main() -> int:
    if len(sys.argv) != 2:
        fail("usage: verify_jsonpath_wheel.py <path-to-whl>")
    path = Path(sys.argv[1])
    if not path.is_file():
        fail(f"missing wheel file {path}")

    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    print(f"sha256: {digest}")
    if digest != EXPECTED_SHA256:
        fail(f"sha256 mismatch: got {digest}, expected {EXPECTED_SHA256}")

    if path.name != EXPECTED_FILENAME:
        fail(f"unexpected filename {path.name}, expected {EXPECTED_FILENAME}")

    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        print("members:")
        for n in names:
            print(f"  {n}")
        if "jsonpath.py" not in names:
            fail("internal module path jsonpath.py not found in wheel")

        metadata = None
        for n in names:
            if n.endswith(".dist-info/METADATA"):
                metadata = zf.read(n).decode("utf-8")
                break
        if metadata is None:
            fail("METADATA not found")
        fields = {}
        for line in metadata.splitlines():
            if ":" in line and not line.startswith(" "):
                k, v = line.split(":", 1)
                fields.setdefault(k.strip(), v.strip())
        print(f"METADATA Name={fields.get('Name')!r} Version={fields.get('Version')!r}")
        if fields.get("Name") != EXPECTED_NAME:
            fail(f"METADATA Name mismatch: {fields.get('Name')!r}")
        if fields.get("Version") != EXPECTED_VERSION:
            fail(f"METADATA Version mismatch: {fields.get('Version')!r}")

        source = zf.read("jsonpath.py").decode("utf-8")
        if "__version__" not in source or EXPECTED_VERSION not in source:
            fail("jsonpath.py does not declare expected __version__")

    # Actual import name / behaviour: execute the module code and call jsonpath().
    mod = types.ModuleType("jsonpath")
    mod.__file__ = "jsonpath.py"
    exec(compile(source, mod.__file__, "exec"), mod.__dict__)
    sample = {"store": {"book": [{"title": "a", "price": 8}, {"title": "b", "price": 13}]}}
    got = mod.jsonpath(sample, "$.store.book[*].title")
    if got != ["a", "b"]:
        fail(f"jsonpath expression returned {got!r}, expected ['a', 'b']")
    print("import name: jsonpath -> OK")
    print(f"expression $.store.book[*].title -> {json.dumps(got)}")
    print("jsonpath wheel verification PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
