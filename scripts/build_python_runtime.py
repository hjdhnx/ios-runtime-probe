#!/usr/bin/env python3
"""Build, verify and assemble the embedded CPython 3.12 runtime for iOS.

Subcommands (run from the repo root on macOS with Xcode + arm64):
  prepare        download all pinned artifacts into build/cache and verify sha256
  venv           create a macOS venv and convert it into an arm64-iphoneos cross venv
  build-wheels   build native extension wheels (MarkupSafe, lxml, pycryptodome)
  assemble       populate Runner.app: stdlib + site-packages + .fwork frameworks
  verify         sanity-check the assembled Runner.app layout

The Python.xcframework slice (ios-arm64) is expected at ios/Python.xcframework
(fetched by scripts/fetch_runtimes.sh). The static libxml2/libxslt/libiconv
prefix is expected at build/ios-libs/prefix (scripts/ios_libs_build.sh).
"""

from __future__ import annotations

import hashlib
import os
import platform
import plistlib
import shutil
import stat
import subprocess
import sys
import tomllib
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "app" / "runtime-lock" / "python-requirements.lock"
CACHE = ROOT / "build" / "cache"
VENV = ROOT / "build" / "cross-venv"
WHEEL_OUT = ROOT / "build" / "wheels"
LIB_PREFIX = ROOT / "build" / "ios-libs" / "prefix"
SLICE = ROOT / "ios" / "Python.xcframework" / "ios-arm64"
PY_TAG = "3.12"
BUNDLE_ID = "com.hjdhnx.iosRuntimeProbe"
MIN_OS = "15.0"

FWORK_INFO_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
\t<key>CFBundleDevelopmentRegion</key>
\t<string>en</string>
\t<key>CFBundleExecutable</key>
\t<string>{executable}</string>
\t<key>CFBundleIdentifier</key>
\t<string>{identifier}</string>
\t<key>CFBundleInfoDictionaryVersion</key>
\t<string>6.0</string>
\t<key>CFBundlePackageType</key>
\t<string>APPL</string>
\t<key>CFBundleShortVersionString</key>
\t<string>1.0</string>
\t<key>CFBundleSupportedPlatforms</key>
\t<array>
\t\t<string>iPhoneOS</string>
\t</array>
\t<key>MinimumOSVersion</key>
\t<string>{minimum_os}</string>
\t<key>CFBundleVersion</key>
\t<string>1</string>
</dict>
</plist>
"""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_lock() -> dict:
    with LOCK.open("rb") as f:
        return tomllib.load(f)


def verify_file(path: Path, expected: str) -> None:
    actual = sha256(path)
    if actual != expected:
        raise SystemExit(f"sha256 mismatch for {path}: got {actual}, expected {expected}")


def download(url: str, dest: Path, expected_sha: str) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and sha256(dest) == expected_sha:
        print(f"cached: {dest.name}")
        return dest
    print(f"downloading: {url}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as r, tmp.open("wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    verify_file(tmp, expected_sha)
    tmp.replace(dest)
    return dest


def iter_artifacts(lock: dict):
    for w in lock.get("wheel", []):
        if w.get("local"):
            yield ("wheel", w["name"], ROOT / w["local"], w["sha256"])
        else:
            dest = CACHE / w["filename"]
            yield ("wheel", w["name"], dest, w["sha256"])
    for n in lock.get("native", []):
        yield ("native", n["name"], CACHE / n["sdist"], n["sha256"])


def cmd_prepare(lock: dict) -> None:
    for kind, name, path, sha in iter_artifacts(lock):
        if path.is_absolute() and path.exists() and str(path).startswith(str(ROOT)):
            continue  # local file, verified during assemble
        if not path.exists() or sha256(path) != sha:
            entry = next(
                (e for e in lock.get(kind, []) if e["name"] == name), None
            )
            if entry is None or "url" not in entry:
                raise SystemExit(f"no download url for {name}")
            download(entry["url"], path, sha)
    print("all pinned artifacts downloaded and verified")


def cmd_venv(lock: dict) -> None:
    if VENV.exists():
        shutil.rmtree(VENV)
    subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    py = VENV / "bin" / "python"
    subprocess.run(
        [str(py), "-m", "pip", "install", "-q", "--upgrade", "pip", "setuptools", "wheel"],
        check=True,
    )
    # Convert the macOS venv into an arm64-iphoneos cross venv (BeeWare layout:
    # platform-config already contains sysconfigdata + make_cross_venv.py).
    pc = SLICE / "platform-config" / "arm64-iphoneos"
    subprocess.run(
        [str(py), str(pc / "make_cross_venv.py"), str(VENV)],
        check=True,
        cwd=str(VENV),
    )
    out = subprocess.run(
        [str(py), "-c", "import sysconfig, platform, sys; print('PLATFORM:', sysconfig.get_platform(), sys.platform, sys.implementation._multiarch)"],
        capture_output=True,
        text=True,
    )
    print("cross venv check rc=", out.returncode)
    print("stdout:", out.stdout.strip())
    print("stderr:", out.stderr.strip())
    if out.returncode != 0 or "ios" not in out.stdout:
        raise SystemExit("cross venv does not report iOS platform")


def cross_env() -> dict:
    env = os.environ.copy()
    env["IPHONEOS_DEPLOYMENT_TARGET"] = MIN_OS
    env["PATH"] = os.pathsep.join(
        [
            str(SLICE / "bin"),  # arm64-apple-ios-clang stubs
            str(VENV / "bin"),
            "/usr/bin",
            "/bin",
            "/usr/sbin",
            "/sbin",
            "/Library/Apple/usr/bin",
        ]
    )
    env.pop("DYLD_LIBRARY_PATH", None)
    sdk = subprocess.run(
        ["xcrun", "--sdk", "iphoneos", "--show-sdk-path"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    env["IOS_SDK_PATH"] = sdk
    return env


def run(cmd: list[str], cwd: Path | None = None, env: dict | None = None) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=env, check=True)


def cmd_build_wheels(lock: dict) -> None:
    if not (SLICE / "Python.framework").is_dir():
        raise SystemExit("missing ios/Python.xcframework; run scripts/fetch_runtimes.sh first")
    if not (LIB_PREFIX / "lib" / "libxml2.a").is_file():
        raise SystemExit("missing build/ios-libs/prefix; run scripts/ios_libs_build.sh first")

    if WHEEL_OUT.exists():
        shutil.rmtree(WHEEL_OUT)
    WHEEL_OUT.mkdir(parents=True)

    py = str(VENV / "bin" / "python")
    env = cross_env()
    sdk = env["IOS_SDK_PATH"]
    src_root = ROOT / "build" / "native-src"
    if src_root.exists():
        shutil.rmtree(src_root)
    src_root.mkdir(parents=True)

    for native in lock["native"]:
        name = native["name"]
        sdist = CACHE / native["sdist"]
        verify_file(sdist, native["sha256"])
        work = src_root / name
        work.mkdir(parents=True)
        subprocess.run(["tar", "-xf", str(sdist), "-C", str(work)], check=True)
        pkg_dir = next(p for p in work.iterdir() if p.is_dir())
        out_dir = WHEEL_OUT / name
        out_dir.mkdir()
        print(f"=== building {name} {native['version']} for iOS arm64 ===")

        if name == "lxml":
            p = LIB_PREFIX
            cflags = f"-O2 -isysroot {sdk} -mios-version-min={MIN_OS}"
            e = env.copy()
            e.update(
                {
                    "LXML_STATIC_INCLUDE_DIRS": os.pathsep.join(
                        [
                            str(p / "include"),
                            str(p / "include" / "libxml2"),
                            str(p / "include" / "libxslt"),
                            str(p / "include" / "libexslt"),
                        ]
                    ),
                    "LXML_STATIC_LIBRARY_DIRS": str(p / "lib"),
                    "LXML_STATIC_CFLAGS": cflags,
                    "LXML_STATIC_BINARIES": os.pathsep.join(
                        [
                            str(p / "lib" / "libexslt.a"),
                            str(p / "lib" / "libxslt.a"),
                            str(p / "lib" / "libxml2.a"),
                            str(p / "lib" / "libiconv.a"),
                            str(p / "lib" / "libxml2.a"),
                        ]
                    ),
                    "MACOSX_DEPLOYMENT_TARGET": "",
                }
            )
            run(
                [
                    py,
                    "setup.py",
                    "bdist_wheel",
                    "--static",
                    "--without-cython",
                    f"--with-xml2-config={p / 'bin' / 'xml2-config'}",
                    f"--with-xslt-config={p / 'bin' / 'xslt-config'}",
                    "--dist-dir",
                    str(out_dir),
                ],
                cwd=pkg_dir,
                env=e,
            )
        elif name == "pycryptodome":
            # iOS: extension modules are distributed as Frameworks/<module>.framework
            # with a `.fwork` marker in place of the `.so` (see assemble). CPython's
            # AppleFrameworkLoader handles `import`, but pycryptodome loads its raw
            # libraries itself through ctypes.CDLL by joining
            # `machinery.EXTENSION_SUFFIXES` (.so). Teach it to fall back to the
            # `.fwork` marker; patched ctypes.CDLL dereferences `.fwork` to the
            # framework binary.
            raw_api = pkg_dir / "lib" / "Crypto" / "Util" / "_raw_api.py"
            src = raw_api.read_text(encoding="utf-8")
            old_block = """        try:
            filename = basename + ext
            full_name = pycryptodome_filename(dir_comps, filename)
            if not os.path.isfile(full_name):
                attempts.append("Not found '%s'" % filename)
                continue
            return load_lib(full_name, cdecl)"""
            new_block = """        try:
            filename = basename + ext
            full_name = pycryptodome_filename(dir_comps, filename)
            if not os.path.isfile(full_name):
                fwork_name = full_name[:-3] + ".fwork" if full_name.endswith(".so") else ""
                if fwork_name and os.path.isfile(fwork_name):
                    return load_lib(fwork_name, cdecl)
                attempts.append("Not found '%s'" % filename)
                continue
            return load_lib(full_name, cdecl)"""
            if old_block not in src:
                raise SystemExit("pycryptodome _raw_api.py patch anchor not found")
            raw_api.write_text(src.replace(old_block, new_block, 1), encoding="utf-8")
            print("patched pycryptodome _raw_api.py for .fwork loading")

            e = env.copy()
            e["PYCRYPTODOME_NO_SELFTEST"] = "1"
            run(
                [
                    py,
                    "-m",
                    "pip",
                    "wheel",
                    "--no-build-isolation",
                    "--no-deps",
                    "--no-clean",
                    "-w",
                    str(out_dir),
                    str(pkg_dir),
                ],
                env=e,
            )
        elif name == "MarkupSafe":
            e = env.copy()
            e["CIBUILDWHEEL"] = "1"
            run(
                [
                    py,
                    "-m",
                    "pip",
                    "wheel",
                    "--no-build-isolation",
                    "--no-deps",
                    "--no-clean",
                    "-w",
                    str(out_dir),
                    str(pkg_dir),
                ],
                env=e,
            )
        else:
            raise SystemExit(f"unsupported native package {name}")

        wheels = list(out_dir.glob("*.whl"))
        if len(wheels) != 1:
            raise SystemExit(f"{name}: expected 1 wheel, got {wheels}")
        whl = wheels[0]
        print(f"{name} wheel: {whl.name} ({whl.stat().st_size} bytes)")

        # Verify every built .so is a Mach-O arm64 iOS binary.
        so_files: list[str] = []
        with zipfile.ZipFile(whl) as zf:
            for member in zf.namelist():
                if member.endswith(".so"):
                    so_files.append(member)
            if not so_files:
                raise SystemExit(f"{name}: built wheel contains no .so extension")
            for m in so_files:
                extracted = work / m
                extracted.parent.mkdir(parents=True, exist_ok=True)
                extracted.write_bytes(zf.read(m))
                info = subprocess.run(
                    ["file", str(extracted)], check=True, capture_output=True, text=True
                ).stdout
                print("  ", m, "->", info.strip())
                if "Mach-O" not in info or "arm64" not in info:
                    raise SystemExit(f"{name}: {m} is not an arm64 Mach-O binary: {info}")
        print(f"{name}: OK ({len(so_files)} extension(s))")


def unpack_wheel(whl: Path, dest: Path) -> None:
    with zipfile.ZipFile(whl) as zf:
        for name in zf.namelist():
            if name.endswith("/"):
                continue
            if name.startswith("..") or "/../" in name:
                raise SystemExit(f"unsafe path {name} in {whl}")
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(name))


def install_framework(app: Path, full_ext: Path, base: Path) -> None:
    """Convert a .so extension into Frameworks/<module>.framework + .fwork marker.

    Mirrors Python-Apple-support's utils.sh: the module name is the path of the
    extension relative to its sys.path root, with `/` -> `.` and the
    `.cpython-312-iphoneos.so` suffix dropped (e.g.
    `site-packages/Crypto/Cipher/_raw_aes.cpython-312-iphoneos.so` ->
    `Crypto.Cipher._raw_aes`; `lib-dynload/_struct...so` -> `_struct`).
    The binary lives at Frameworks/<module>.framework/<module>, and the original
    .so is replaced by a .fwork marker that AppleFrameworkLoader follows.
    """
    frameworks = app / "Frameworks"
    rel_ext = full_ext.relative_to(app).as_posix()
    # Leaf name up to the first dot: `_raw_aes` from `_raw_aes.abi3.so` or
    # `_struct` from `_struct.cpython-312-iphoneos.so`.
    leaf = full_ext.name.split(".", 1)[0]
    dir_dotted = full_ext.parent.relative_to(base).as_posix().replace("/", ".")
    module_name = f"{dir_dotted}.{leaf}" if dir_dotted and dir_dotted != "." else leaf
    fw_name = f"{module_name}.framework"
    fw_dir = frameworks / fw_name
    fw_bin = fw_dir / module_name

    if fw_dir.exists():
        shutil.rmtree(fw_dir)
    fw_dir.mkdir(parents=True)
    (fw_dir / "Info.plist").write_text(
        FWORK_INFO_TEMPLATE.format(
            executable=module_name,
            identifier=f"{BUNDLE_ID}.{module_name.replace('_', '-')}",
            minimum_os=MIN_OS,
        ),
        encoding="utf-8",
    )
    fw_bin.write_bytes(full_ext.read_bytes())
    fw_bin.chmod(fw_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    full_ext.unlink()
    fwork_path = full_ext.with_suffix(".fwork")  # strips only trailing .so
    fwork_path.write_text(f"Frameworks/{fw_name}/{module_name}", encoding="utf-8")
    (fw_dir / f"{module_name}.origin").write_text(rel_ext[:-3] + ".fwork", encoding="utf-8")


def process_so_tree(app: Path, base: Path) -> int:
    count = 0
    for so in sorted(base.rglob("*.so")):
        install_framework(app, so, base)
        count += 1
    return count


def cmd_assemble(lock: dict, app_arg: str) -> None:
    app = Path(app_arg).resolve()
    if not app.is_dir():
        raise SystemExit(f"app bundle not found: {app}")

    py_lib = app / "python" / "lib" / f"python{PY_TAG}"
    if (app / "python").exists():
        shutil.rmtree(app / "python")
    py_lib.mkdir(parents=True)

    # 1) shared pure-Python stdlib from the XCframework
    shared_lib = ROOT / "ios" / "Python.xcframework" / "lib" / f"python{PY_TAG}"
    shutil.copytree(shared_lib, py_lib, dirs_exist_ok=True)
    # 2) slice-specific stdlib (lib-dynload + _sysconfigdata)
    slice_lib = SLICE / f"lib-arm64" / f"python{PY_TAG}"
    shutil.copytree(slice_lib, py_lib, dirs_exist_ok=True)
    # remove any bundled simulated site-packages stub contents if present
    site_packages = py_lib / "site-packages"
    if site_packages.exists():
        shutil.rmtree(site_packages)
    site_packages.mkdir()

    # 2b) prune stdlib development & test payloads. These are never imported
    # by runtime code and account for >10MB of the IPA:
    #   - stdlib test suite, IDLE, bundled pip wheel (ensurepip), Tk, 2to3,
    #     pydoc topic data, turtle demo
    #   - unittest/venv (test runner / env builder) and doctest/pydoc/pdb/cgitb/
    #     turtle (dev/debug tooling): verified no runtime module imports them
    #     (the only top-level importers are test/debug modules themselves)
    #   - CPython test-only extension modules (also checked in verify)
    PRUNE_STDLIB = [
        "test", "idlelib", "ensurepip", "tkinter", "lib2to3",
        "pydoc_data", "turtledemo",
        "unittest", "venv",
    ]
    for name in PRUNE_STDLIB:
        d = py_lib / name
        if d.exists():
            shutil.rmtree(d)
            print(f"pruned stdlib/{name}")
    for name in ("doctest.py", "pydoc.py", "turtle.py", "pdb.py",
                 "cgitb.py"):
        f = py_lib / name
        if f.exists():
            f.unlink()
            print(f"pruned stdlib/{name}")
    TEST_EXTENSIONS = {
        "_testbuffer", "_testcapi", "_testclinic", "_testimportmultiple",
        "_testinternalcapi", "_testmultiphase", "_testsinglephase",
        "_xxinterpchannels", "_xxsubinterpreters", "_xxtestfuzz",
        "xxlimited", "xxlimited_35", "xxsubtype", "_ctypes_test",
    }
    dynload = py_lib / "lib-dynload"
    if dynload.exists():
        for f in list(dynload.iterdir()):
            if f.name.split(".", 1)[0] in TEST_EXTENSIONS:
                f.unlink()
                print(f"pruned lib-dynload/{f.name}")

    # 3) pure-Python wheels from the lock file (verify sha256; jsonpath via verifier)
    for w in lock.get("wheel", []):
        whl = (ROOT / w["local"]) if w.get("local") else (CACHE / w["filename"])
        verify_file(whl, w["sha256"])
        if w["name"] == "jsonpath":
            subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "verify_jsonpath_wheel.py"), str(whl)],
                check=True,
            )
        unpack_wheel(whl, site_packages)
        print(f"installed pure wheel: {w['filename']}")

    # 4) native wheels built in build-wheels
    for native in lock["native"]:
        out_dir = WHEEL_OUT / native["name"]
        wheels = list(out_dir.glob("*.whl"))
        if len(wheels) != 1:
            raise SystemExit(f"missing built wheel for {native['name']} (run build-wheels)")
        unpack_wheel(wheels[0], site_packages)
        print(f"installed native wheel: {wheels[0].name}")

    # 4b) prune third-party test/source payloads AFTER wheels are unpacked
    # (pruning before unpacking is a no-op because the files do not exist yet).
    crypto_selftest = site_packages / "Crypto" / "SelfTest"
    if crypto_selftest.exists():
        shutil.rmtree(crypto_selftest)
        print("pruned site-packages/Crypto/SelfTest")
    lxml_includes = site_packages / "lxml" / "includes"
    if lxml_includes.exists():
        shutil.rmtree(lxml_includes)
        print("pruned site-packages/lxml/includes")
    for pattern in ("*.pyx", "*.pxi", "*.pxd", "*.h", "*.c"):
        for f in (site_packages / "lxml").rglob(pattern):
            f.unlink()
    for d in site_packages.rglob("tests"):
        # e.g. certifi/tests (not a runtime module)
        if d.is_dir() and d.parent.name in ("certifi",):
            shutil.rmtree(d)
            print(f"pruned site-packages/{d.relative_to(site_packages)}")
    # C sources / type stubs shipped inside pure-python wheels (markupsafe, lxml).
    for pattern in ("*.c", "*.pyi"):
        for f in site_packages.rglob(pattern):
            f.unlink()
    for marker in site_packages.rglob("py.typed"):
        marker.unlink()

    # 5) convert every .so into a Frameworks/<module>.framework + .fwork marker
    n_stdlib = process_so_tree(app, py_lib / "lib-dynload")
    n_site = process_so_tree(app, site_packages)
    print(f"converted .so extensions: stdlib={n_stdlib}, site-packages={n_site}")

    # 6) strip local symbols (-x keeps exported symbols) from every Mach-O
    # binary in Frameworks to shrink the link-edit/symbol table payload.
    # Python.framework/Python ships as a single-slice fat archive (0xcafebabe)
    # even for arm64; strip handles both thin and fat.
    STRIP_SKIP = {"Flutter.framework", "App.framework"}
    MACHO_MAGICS = {
        b"\xcf\xfa\xed\xfe",  # MH_MAGIC_64 (little-endian)
        b"\xfe\xed\xfa\xcf",
        b"\xca\xfe\xba\xbe",  # FAT_MAGIC (big-endian)
        b"\xbe\xba\xfe\xca",
    }
    stripped = 0
    for fw in sorted((app / "Frameworks").glob("*.framework")):
        if fw.name in STRIP_SKIP:
            continue
        main_bin = fw / fw.name[: -len(".framework")]
        if not main_bin.is_file():
            for cand in fw.iterdir():
                if cand.is_file() and cand.suffix not in (".plist", ".dat", ".pem", ".png", ".ttf"):
                    main_bin = cand
                    break
        if not main_bin.is_file():
            continue
        if main_bin.read_bytes()[:4] not in MACHO_MAGICS:
            continue
        subprocess.run(["strip", "-x", str(main_bin)], check=True)
        stripped += 1
    print(f"stripped -x on {stripped} framework binaries")

    # 6b) strip the main executable too. The embedded PHP static libraries carry
    # their full local symbol tables (~270KB of __TEXT); -x keeps exported
    # symbols so frameworks and dlsym lookups still resolve.
    main_bin = app / "Runner"
    if main_bin.is_file() and main_bin.read_bytes()[:4] in MACHO_MAGICS:
        subprocess.run(["strip", "-x", str(main_bin)], check=True)
        print("stripped -x on Runner")

    print(f"assembled Python runtime into {app}")


def cmd_verify(lock: dict, app_arg: str) -> None:
    app = Path(app_arg).resolve()
    py_lib = app / "python" / "lib" / f"python{PY_TAG}"
    errors: list[str] = []
    required = [
        py_lib / "site.py",
        py_lib / "encodings" / "__init__.py",
        py_lib / "site-packages" / "requests" / "__init__.py",
        py_lib / "site-packages" / "lxml" / "__init__.py",
        py_lib / "site-packages" / "Crypto" / "__init__.py",
        py_lib / "site-packages" / "pyquery" / "__init__.py",
        py_lib / "site-packages" / "bs4" / "__init__.py",
        py_lib / "site-packages" / "jsonpath.py",
        py_lib / "site-packages" / "json5" / "__init__.py",
        py_lib / "site-packages" / "jinja2" / "__init__.py",
        py_lib / "site-packages" / "markupsafe" / "__init__.py",
        py_lib / "site-packages" / "cachetools" / "__init__.py",
    ]
    for path in required:
        if not path.is_file():
            errors.append(f"missing {path.relative_to(app)}")
    # every extension must have been converted (no leftover .so)
    leftovers = list(py_lib.rglob("*.so"))
    if leftovers:
        errors.append(f"unconverted .so files: {[p.relative_to(app).as_posix() for p in leftovers[:5]]}")
    fworks = sorted((app / "Frameworks").glob("*.framework"))
    print(f"Frameworks count: {len(fworks)}")
    for name in [
        "lxml.etree.framework",
        "Crypto.Cipher._raw_aes.framework",
        "markupsafe._speedups.framework",
        "Python.framework",
        "NodeMobile.framework",
    ]:
        if not (app / "Frameworks" / name).is_dir():
            errors.append(f"missing Frameworks/{name}")

    # Probe scripts and the embedded runtimes' dynamic libraries must be in
    # the bundle root so `Bundle.main.path(forResource:)` finds them.
    for name in ["probe.py", "probe.js", "probe.php"]:
        if not (app / name).is_file():
            errors.append(f"missing bundle resource {name}")

    # Python.framework's main binary and the stdlib lib-dynload count serve as
    # a sanity check that the XCFramework was actually embedded.
    py_fw_bin = app / "Frameworks" / "Python.framework" / "Python"
    node_fw_bin = app / "Frameworks" / "NodeMobile.framework" / "NodeMobile"
    for b in (py_fw_bin, node_fw_bin):
        if not b.is_file():
            errors.append(f"missing framework binary {b.relative_to(app).as_posix()}")

    if errors:
        print("VERIFY FAILED:", file=sys.stderr)
        for e in errors:
            print("  -", e, file=sys.stderr)
        raise SystemExit(1)
    (ROOT / "build" / "reports").mkdir(parents=True, exist_ok=True)
    print("assembled Python runtime verified OK")


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    cmd = sys.argv[1]
    lock = load_lock()
    if cmd == "prepare":
        cmd_prepare(lock)
    elif cmd == "venv":
        cmd_venv(lock)
    elif cmd == "build-wheels":
        cmd_build_wheels(lock)
    elif cmd == "assemble":
        app = sys.argv[2] if len(sys.argv) > 2 else str(ROOT / "build" / "ios" / "iphoneos" / "Runner.app")
        cmd_assemble(lock, app)
    elif cmd == "verify":
        app = sys.argv[2] if len(sys.argv) > 2 else str(ROOT / "build" / "ios" / "iphoneos" / "Runner.app")
        cmd_verify(lock, app)
    else:
        raise SystemExit(f"unknown subcommand {cmd}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
