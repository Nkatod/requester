"""Item 1: dependencies, wheels, binary parts, import cost, HTTP/3 switch-off."""

import importlib.metadata as md
import re
import subprocess
import sys
import time
import warnings
from pathlib import Path

warnings.simplefilter("ignore")
ROOT = Path(__file__).resolve().parents[2]
LOCK = (ROOT / "uv.lock").read_text(encoding="utf-8")


def closure(name: str, seen: dict[str, str] | None = None) -> dict[str, str]:
    seen = {} if seen is None else seen
    dist = md.distribution(name)
    seen[dist.metadata["Name"]] = dist.version
    for req in dist.requires or []:
        if "extra ==" in req:
            continue
        dep = re.split(r"[ ;<>=!\[(]", req, maxsplit=1)[0]
        if "sys_platform" in req and "win32" not in req and "!=" not in req:
            continue
        if dep.lower() not in {k.lower() for k in seen}:
            try:
                closure(dep, seen)
            except md.PackageNotFoundError:
                pass
    return seen


def wheel_kind(pkg: str) -> str:
    m = re.search(
        rf'\[\[package\]\]\nname = "{re.escape(pkg.lower().replace("_", "-"))}"\n(.*?)(?=\n\[\[package\]\]|\Z)',
        LOCK,
        re.S,
    )
    if not m:
        return "?"
    urls = re.findall(r'url = "[^"]*/([^/"]+\.whl)"', m.group(1))
    win = [u for u in urls if "win_amd64" in u]
    if win:
        return "binary wheel: " + win[-1]
    pure = [u for u in urls if u.endswith("none-any.whl")]
    return "pure wheel" if pure else "NO WHEEL (sdist only?)"


def size_mb(pkg: str) -> float:
    d = md.distribution(pkg)
    total = sum(
        Path(str(d.locate_file(f))).stat().st_size
        for f in d.files or []
        if Path(str(d.locate_file(f))).exists()
    )
    return total / 1e6


for root, extra in (
    ("niquests", ""),
    ("httpx2", "httpx2 extras: http2(h2), brotli, zstd; + truststore"),
):
    print(f"\n== {root} {extra}")
    deps = closure(root)
    if root == "httpx2":
        for e in ("truststore", "h2", "brotli", "zstandard"):
            closure(e, deps)
    total = 0.0
    for name, ver in sorted(deps.items()):
        s = size_mb(name)
        total += s
        print(f"  {name:20s} {ver:12s} {s:6.1f} MB  {wheel_kind(name)}")
    print(f"  total ~{total:.1f} MB")

print("\n== import time (fresh interpreter, best of 3, warm .pyc)")
for code in (
    "import niquests",
    "import httpx2",
    "import httpx2, truststore, ssl; truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)",
):
    best = 1e9
    for _ in range(3):
        t0 = time.perf_counter()
        subprocess.run([sys.executable, "-W", "ignore", "-c", code], check=True)
        best = min(best, time.perf_counter() - t0)
    print(f"  `{code}`: {best * 1000:.0f} ms (incl. interpreter start)")
subprocess.run([sys.executable, "-c", "pass"])
t0 = time.perf_counter()
subprocess.run([sys.executable, "-c", "pass"])
print(f"  baseline empty interpreter: {(time.perf_counter() - t0) * 1000:.0f} ms")

code = r"""
import sys, warnings
warnings.simplefilter('ignore')
import niquests
s = niquests.Session(disable_http3=True)
print('qh3 imported after Session(disable_http3=True):', 'qh3' in sys.modules)
print('jh2 imported:', 'jh2' in sys.modules, '| h11 imported:', 'h11' in sys.modules)
print('urllib3 module is urllib3-future:', sys.modules['urllib3'].__name__, getattr(sys.modules['urllib3'], '__version__', '?'))
import importlib.metadata as md
try:
    md.distribution('urllib3'); print('stock urllib3 also installed')
except md.PackageNotFoundError:
    print('stock urllib3 NOT installed (urllib3-future provides the `urllib3` import name)')
"""
print(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout)
