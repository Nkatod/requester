"""Bonus for T-013: which exception types each library raises for typical network failures."""

import httpx2
import lab
import niquests
from harness import section


def closed_port() -> int:
    return lab.free_port()


rs_cut = lab.RawServer(
    lambda h, b, cn: b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nshort"
)  # truncated body
rs_garbage = lab.RawServer(lambda h, b, cn: b"NOT HTTP AT ALL\r\n\r\n")


def run(label, nq_fn, hx_fn):
    for lib, fn in (("niquests", nq_fn), ("httpx2", hx_fn)):
        try:
            r = fn()
            print(f"  {label} [{lib}]: no error -> {r}")
        except Exception as e:  # noqa: BLE001
            mro = [c.__name__ for c in type(e).__mro__[:4]]
            print(
                f"  {label} [{lib}]: {type(e).__name__} (mro {mro}) cause={type(e.__cause__).__name__ if e.__cause__ else None} msg={str(e)[:110]!r}"
            )


section("error classes")
p = closed_port()
run(
    "connection refused",
    lambda: niquests.get(f"http://127.0.0.1:{p}/"),
    lambda: httpx2.get(f"http://127.0.0.1:{p}/"),
)
run(
    "truncated body (Content-Length 100, 5 sent)",
    lambda: niquests.get(rs_cut.url("/"), timeout=2).content,
    lambda: httpx2.get(rs_cut.url("/"), timeout=2).content,
)
run(
    "garbage instead of HTTP",
    lambda: niquests.get(rs_garbage.url("/")),
    lambda: httpx2.get(rs_garbage.url("/")),
)
run(
    "TLS to plain-HTTP server",
    lambda: niquests.get(f"https://127.0.0.1:{rs_cut.port}/", verify=False, timeout=2),
    lambda: httpx2.get(f"https://127.0.0.1:{rs_cut.port}/", verify=False, timeout=2),
)
run("invalid URL", lambda: niquests.get("http://"), lambda: httpx2.get("http://"))
run(
    "unsupported scheme",
    lambda: niquests.get("ftp://127.0.0.1/"),
    lambda: httpx2.get("ftp://127.0.0.1/"),
)
rs_cut.close()
rs_garbage.close()
