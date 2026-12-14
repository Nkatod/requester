"""httpx2 items 8, 9, 10, 12, 13."""

import gzip
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urljoin

import httpx2
import lab
from check_nq_misc import URLS
from harness import section, t

c = lab.Certs()
tls = lab.AsgiServer(ssl_files=(c.server_crt, c.server_key))
CTX = ssl.create_default_context(cafile=str(c.ca_pem))


def redirects() -> None:
    section("httpx2 item 8: redirects")
    sink = lab.RawServer(lambda h, b, cn: lab.http_response(b"final"))
    first = lab.RawServer()

    def respond(head: bytes, body: bytes, conn):
        path = head.split(b" ")[1].decode()
        if path.startswith("/r/"):
            code, target = path[3:].split("/", 1)
            loc = {
                "same": "/final",
                "other-port": f"http://127.0.0.1:{sink.port}/final",
                "other-host": f"http://localhost:{sink.port}/final",
            }[target]
            return lab.http_response(
                b"", f"{code} Redirect", [("Location", loc), ("Set-Cookie", "hop=1")]
            )
        return lab.http_response(b"final-here")

    first.responder = respond
    cl = httpx2.Client()

    def manual(code: int, method: str, body: bytes | None):
        url = first.url(f"/r/{code}/same")
        chain = []
        for _ in range(5):
            r = cl.request(method, url, content=body, headers={"Authorization": "Bearer X"})
            chain.append((r.status_code, r.headers.get("Location"), method))
            if r.is_redirect:
                url = urljoin(url, r.headers["Location"])
                if r.status_code == 303 or (r.status_code in (301, 302) and method == "POST"):
                    method, body = "GET", None
                continue
            break
        return chain, [x.split(b"\r\n")[0].decode() for x in first.requests[-len(chain) :]]

    for code in (301, 302, 303, 307, 308):
        t(f"manual chain {code} POST", lambda code=code: manual(code, "POST", b"payload"))
    t(
        "Set-Cookie on 3xx hop readable",
        lambda: cl.get(first.url("/r/302/same")).headers.get_list("set-cookie"),
    )
    r = cl.post(first.url("/r/303/same"), content=b"x")
    nr = r.next_request
    t(
        "response.next_request (library-built): method/url/auth dropped?",
        lambda: (nr.method, str(nr.url), "authorization" in nr.headers),
    )
    cl2 = httpx2.Client(follow_redirects=True)
    t(
        "auto-follow POST 303: history methods",
        lambda: (
            [h.request.method for h in cl2.post(first.url("/r/303/same"), content=b"x").history],
            first.requests[-1].split(b"\r\n")[0].decode(),
        ),
    )
    for tgt in ("same", "other-port", "other-host"):
        r = cl2.get(first.url(f"/r/302/{tgt}"), headers={"Authorization": "Bearer SECRET"})
        srv = first if tgt == "same" else sink
        print(
            f"  auto-follow 302 to {tgt}: status={r.status_code} hops={len(r.history)} Authorization forwarded={'Authorization' in srv.requests[-1].decode()}"
        )
    t("max_redirects default", lambda: httpx2.Client().max_redirects)
    first.close()
    sink.close()


def response_shape() -> None:
    section("httpx2 item 9: response headers + sizes + decompression")
    rs = lab.RawServer(
        lambda h, b, cn: lab.http_response(
            b"hi",
            headers=[
                ("X-Dup", "1"),
                ("set-cookie", "a=1"),
                ("SET-COOKIE", "b=2"),
                ("Set-Cookie", "c=3"),
                ("X-Dup", "2"),
                ("Weird-CASE", "v"),
            ],
        )
    )
    r = httpx2.Client().get(rs.url("/"))
    print("  headers.raw:", r.headers.raw)
    print("  headers.multi_items():", r.headers.multi_items())
    print("  get_list('set-cookie'):", r.headers.get_list("set-cookie"))
    print("  dict(headers) (merged):", dict(r.headers))
    rs.close()
    cl = httpx2.Client(verify=CTX)
    for path in ("/gzip", "/deflate", "/br", "/zstd"):
        with cl.stream("GET", tls.url(path)) as r:
            r.read()
            print(
                f"  {path}: Content-Encoding={r.headers.get('content-encoding')} wire(content-length)={r.headers['content-length']} decoded={len(r.content)} num_bytes_downloaded={r.num_bytes_downloaded}"
            )
    chunked = lab.RawServer(
        lambda h, b, cn: (
            b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nTransfer-Encoding: chunked\r\n\r\n"
            + (lambda z: f"{len(z):x}\r\n".encode() + z + b"\r\n0\r\n\r\n")(
                gzip.compress(b"A" * 100000)
            )
        )
    )
    with httpx2.Client().stream("GET", chunked.url("/")) as r:
        n = sum(len(ch) for ch in r.iter_bytes())
        print(
            f"  chunked gzip (no Content-Length): decoded={n} num_bytes_downloaded={r.num_bytes_downloaded}"
        )
    chunked.close()
    code = (
        "import sys; sys.modules['brotli']=None; sys.modules['brotlicffi']=None; sys.modules['zstandard']=None\n"
        "import warnings; warnings.simplefilter('ignore')\n"
        "import httpx2, ssl\n"
        f"ctx = ssl.create_default_context(cafile={str(c.ca_pem)!r})\n"
        "cl = httpx2.Client(verify=ctx)\n"
        "for p in ('/gzip','/deflate','/br','/zstd'):\n"
        "    try:\n"
        f"        r = cl.get('{tls.url('')}'+p)\n"
        "        print('   ', p, 'decoded', len(r.content), 'ok' if r.content[:3]==b'The' else 'NOT DECODED')\n"
        "    except Exception as e: print('   ', p, '!!', type(e).__name__, str(e)[:100])\n"
        f"print('    Accept-Encoding sent:', cl.get('{tls.url('/echo')}').json()['headers'][2])\n"
    )
    print("  without brotli/zstandard packages:")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    print(out.stdout[:1200], out.stderr[-300:] if out.returncode else "")


def streaming_to_file() -> None:
    section("httpx2 item 10: stream to file with progress and size limit")
    size, limit = 200_000_000, 30_000_000
    cl = httpx2.Client(verify=CTX, http2=True)
    with tempfile.TemporaryDirectory() as d:
        dest = Path(d) / "out.bin"
        t0 = time.perf_counter()
        ticks = done = 0
        aborted = False
        with (
            cl.stream("GET", tls.url(f"/stream?size={size}&chunk=262144")) as r,
            dest.open("wb") as f,
        ):
            total = int(r.headers["content-length"])
            for chunk in r.iter_raw(262144):
                f.write(chunk)
                done += len(chunk)
                ticks += 1
                if done > limit:
                    aborted = True
                    break  # leaving the `with` closes the stream (RST_STREAM on h2)
        print(
            f"  streamed {done / 1e6:.1f} MB of {total / 1e6:.0f} MB in {time.perf_counter() - t0:.2f}s, ticks={ticks}, aborted={aborted}, file={dest.stat().st_size / 1e6:.1f} MB, num_bytes_downloaded={r.num_bytes_downloaded}"
        )
        print("  client usable after abort:", cl.get(tls.url("/echo")).status_code)
    with tempfile.TemporaryDirectory() as d, (Path(d) / "f").open("wb") as f:
        t0 = time.perf_counter()
        n = 0
        with cl.stream("GET", tls.url("/stream?size=100000000&chunk=1048576")) as r:
            for ch in r.iter_bytes(1 << 20):
                f.write(ch)
                n += len(ch)
        print(
            f"  full 100 MB over local TLS h2: {n / 1e6:.0f} MB in {time.perf_counter() - t0:.2f}s"
        )


def cookies() -> None:
    section("httpx2 item 12: built-in cookie handling off")
    import http.cookiejar as cj

    rs = lab.RawServer(
        lambda h, b, cn: lab.http_response(
            b"ok", headers=[("Set-Cookie", "sid=abc; Path=/"), ("Set-Cookie", "x=1")]
        )
    )
    cl = httpx2.Client()
    cl.get(rs.url("/a"))
    cl.get(rs.url("/b"))
    print(
        f"  default: jar={len(cl.cookies.jar)} cookies, 2nd request sent Cookie: {'Cookie:' in rs.requests[1].decode()}"
    )
    cl = httpx2.Client()
    cl.cookies.jar.set_policy(cj.DefaultCookiePolicy(allowed_domains=[]))
    n = len(rs.requests)
    cl.get(rs.url("/a"))
    r = cl.get(rs.url("/b"))
    print(
        f"  policy allowed_domains=[]: jar={len(cl.cookies.jar)}, 2nd request sent Cookie: {'Cookie:' in rs.requests[n + 1].decode()}, Set-Cookie readable: {r.headers.get_list('set-cookie')}"
    )

    # alternative: cookie jar subclass that ignores extract
    class NullJar(cj.CookieJar):
        def extract_cookies(self, response, request):  # noqa: ARG002
            return None

        def set_cookie(self, cookie):  # noqa: ARG002
            return None

    cl = httpx2.Client()
    cl.cookies.jar = NullJar()
    n = len(rs.requests)
    cl.get(rs.url("/a"))
    cl.get(rs.url("/b"))
    print(
        f"  NullJar replacement: jar={len(cl.cookies.jar)}, 2nd request sent Cookie: {'Cookie:' in rs.requests[n + 1].decode()}"
    )
    n = len(rs.requests)
    cl.get(rs.url("/c"), headers={"Cookie": "manual=1; other=2"})
    print(
        "  manual Cookie header:",
        [ln for ln in rs.requests[n].decode().split("\r\n") if ln.lower().startswith("cookie")],
    )
    rs.close()


def url_as_is() -> None:
    section("httpx2 item 13: URL as typed vs bytes on the wire")
    rs = lab.RawServer()
    cl = httpx2.Client()
    for u in URLS:
        n = len(rs.requests)
        try:
            cl.get(rs.url(u))
            sent = rs.requests[n].split(b"\r\n")[0].decode("latin-1").split(" ")[1]
            print(f"  {u!r:50s} -> {sent!r}  [{'same' if sent == u else 'CHANGED'}]")
        except Exception as e:  # noqa: BLE001
            print(f"  {u!r:50s} -> !! {type(e).__name__}: {str(e)[:100]}")
    print("  workaround: build_request then replace request.url.raw_path via httpx2.URL(raw)?")
    for u in (
        "/a b/c?q=hello world",
        "/p%7Euser/%2f/%zz?x=%2f",
        "/a/../b/./c",
        "/q?",
        "/x?a[]=1|2^{x}",
    ):
        n = len(rs.requests)
        try:
            req = cl.build_request("GET", rs.url("/x"))
            host_url = httpx2.URL(rs.url("/x"))
            req.url = httpx2.URL(
                scheme=host_url.scheme,
                host=host_url.host,
                port=host_url.port,
                raw_path=u.encode("utf-8"),
            )
            cl.send(req)
            print(
                f"    {u!r} -> {rs.requests[n].split(b'\\r\\n')[0].decode('latin-1').split(' ')[1]!r}"
            )
        except Exception as e:  # noqa: BLE001
            print(f"    {u!r} -> !! {type(e).__name__}: {str(e)[:120]}")
    rs.close()


if __name__ == "__main__":
    which = sys.argv[1:] or ["8", "9", "10", "12", "13"]
    for name, fn in (
        ("8", redirects),
        ("9", response_shape),
        ("10", streaming_to_file),
        ("12", cookies),
        ("13", url_as_is),
    ):
        if name in which:
            fn()
    tls.close()
