"""Item 11 for both libraries: what exactly goes on the wire (HTTP/1.1, raw byte capture)."""

import httpx2
import lab
import niquests
from harness import section
from urllib3_future.util import SKIP_HEADER

rs = lab.RawServer()


def wire(n: int) -> str:
    return " | ".join(x.decode("latin-1").replace("\r\n", " / ") for x in rs.requests[n:])


def nq(label: str, method: str = "GET", **kw) -> None:
    n = len(rs.requests)
    try:
        niquests.Session(disable_http3=True).request(method, rs.url("/"), **kw)
        print(f"  [nq] {label}: {wire(n)}")
    except Exception as e:  # noqa: BLE001
        print(f"  [nq] {label}: !! {type(e).__name__}: {str(e)[:110]}")


def hx(label: str, method: str = "GET", strip: tuple[str, ...] = (), **kw) -> None:
    n = len(rs.requests)
    try:
        with httpx2.Client() as cl:
            req = cl.build_request(method, rs.url("/"), **kw)
            for h in strip:
                req.headers.pop(h, None)
            cl.send(req)
        print(f"  [hx] {label}: {wire(n)}")
    except Exception as e:  # noqa: BLE001
        print(f"  [hx] {label}: !! {type(e).__name__}: {str(e)[:110]}")


section("defaults added silently")
nq("plain GET")
hx("plain GET")
nq("POST data=bytes", "POST", data=b"abc")
hx("POST content=bytes", "POST", content=b"abc")
nq("POST json=", "POST", json={"a": 1})
hx("POST json=", "POST", json={"a": 1})

section("removing default headers")
nq(
    "headers None (Accept, Connection) + SKIP_HEADER (User-Agent, Accept-Encoding)",
    headers={
        "User-Agent": SKIP_HEADER,
        "Accept-Encoding": SKIP_HEADER,
        "Accept": None,
        "Connection": None,
    },
)
nq(
    "headers=None for UA/AE only (NOT enough)",
    headers={"User-Agent": None, "Accept-Encoding": None},
)
hx("build_request + pop defaults", strip=("user-agent", "accept", "accept-encoding", "connection"))

section("case / duplicates / order of request headers")
nq("mixed case names (dict)", headers={"X-Custom-CASE": "v", "lower-case": "1", "UPPER": "2"})
hx("mixed case names (list)", headers=[("X-Custom-CASE", "v"), ("lower-case", "1"), ("UPPER", "2")])
nq("duplicate names via list of tuples", headers=[("X-A", "1"), ("X-A", "2")])
hx("duplicate names via list of tuples", headers=[("X-A", "1"), ("X-A", "2"), ("x-a", "3")])
nq("value as list (dup attempt)", headers={"X-A": ["1", "2"]})
import urllib3.contrib.hface.protocols.http1._h11 as h11mod  # noqa: E402  (niquests uses the `urllib3` import name)

orig_cap = h11mod.capitalize_header_name
h11mod.capitalize_header_name = lambda name: name  # type: ignore[assignment]
nq(
    "mixed case with monkeypatched capitalize_header_name",
    headers={"X-Custom-CASE": "v", "lower-case": "1", "UPPER": "2"},
)
h11mod.capitalize_header_name = orig_cap  # type: ignore[assignment]
nq("explicit Host override", headers={"Host": "virtual.example"})
hx("explicit Host override", headers={"Host": "virtual.example"})
nq("empty header value", headers={"X-Empty": ""})
hx("empty header value", headers={"X-Empty": ""})

section("methods and bodies")
for m in ("PURGE", "PROPFIND", "foo"):
    nq(f"method {m}", m)
    hx(f"method {m}", m)
nq("GET with body", data=b"hello")
hx("GET with body", content=b"hello")
nq("DELETE with body", "DELETE", data=b"hello")
hx("DELETE with body", "DELETE", content=b"hello")
nq("GET with JSON body", json={"a": 1})
hx("GET with JSON body", json={"a": 1})
nq("TRACE/CONNECT-like unusual: OPTIONS * ?", "OPTIONS")
rs.close()
