"""niquests items 8, 9, 10, 12, 13 (redirects, response, streaming, cookies, URL as-is)."""

import gzip
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urljoin

import lab
import niquests
from harness import section, t

c = lab.Certs()
tls = lab.AsgiServer(ssl_files=(c.server_crt, c.server_key))
CA = str(c.ca_pem)


# ----------------------------------------------------------------------------- item 8
def redirects() -> None:
    section("niquests item 8: redirects")
    sink = lab.RawServer(lambda h, b, cn: lab.http_response(b"final"))
    first = lab.RawServer()  # replaced responder below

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
    s = niquests.Session(disable_http3=True)

    # manual following with allow_redirects=False and chain capture
    def manual(code: int, method: str, body: bytes | None):
        url = first.url(f"/r/{code}/same")
        chain = []
        for _ in range(5):
            r = s.request(
                method, url, data=body, headers={"Authorization": "Bearer X"}, allow_redirects=False
            )
            chain.append((r.status_code, r.headers.get("Location"), method))
            if r.is_redirect:
                url = urljoin(url, r.headers["Location"])
                if r.status_code == 303 or (r.status_code in (301, 302) and method == "POST"):
                    method, body = "GET", None  # our policy, like Postman/browsers
                continue
            break
        return chain, [x.split(b"\r\n")[0].decode() for x in first.requests[-len(chain) :]]

    for code in (301, 302, 303, 307, 308):
        t(f"manual chain {code} POST", lambda code=code: manual(code, "POST", b"payload"))
    t(
        "is_redirect / next present on response",
        lambda: (lambda r: (r.is_redirect, r.next is not None))(
            s.get(first.url("/r/302/same"), allow_redirects=False)
        ),
    )
    t(
        "Set-Cookie on a 3xx hop readable",
        lambda: s.get(first.url("/r/302/same"), allow_redirects=False).raw.headers.getlist(
            "set-cookie"
        ),
    )

    # what the library does automatically (informational)
    n = len(sink.requests)
    t(
        "auto-follow POST 303: methods seen by hops",
        lambda: [
            r.request.method
            for r in s.post(first.url("/r/303/same"), data=b"x", allow_redirects=True).history
        ],
    )
    for tgt in ("same", "other-port", "other-host"):
        before = len(first.requests), len(sink.requests)
        r = t(
            f"auto-follow 302 to {tgt}: final status",
            lambda tgt=tgt: (
                s.get(
                    first.url(f"/r/302/{tgt}"),
                    headers={"Authorization": "Bearer SECRET"},
                    allow_redirects=True,
                ).status_code
            ),
        )
        srv = first if tgt == "same" else sink
        last = srv.requests[-1].decode()
        print(
            f"      Authorization forwarded to redirect target: {'Authorization' in last} (history hops: {len(s.get(first.url(f'/r/302/{tgt}'), allow_redirects=True).history)})"
        )
    t("max redirects/TooManyRedirects param", lambda: niquests.Session().max_redirects)
    first.close()
    sink.close()


# ----------------------------------------------------------------------------- item 9
def response_shape() -> None:
    section("niquests item 9: response headers + sizes + decompression")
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
    r = niquests.Session(disable_http3=True).get(rs.url("/"), stream=True)
    print("  raw.headers.items():", list(r.raw.headers.items()))
    print(
        "  server sent order: X-Dup, set-cookie, SET-COOKIE, Set-Cookie, X-Dup, Weird-CASE, Content-Length"
    )
    print("  r.headers (merged):", dict(r.headers))
    print("  getlist('set-cookie'):", r.raw.headers.getlist("set-cookie"))
    # alternative: raw http bytes via low-level? check the oheaders
    print("  r.oheaders:", list(r.oheaders.items()), "(Set-Cookie missing here)")
    rs.close()
    for path in ("/gzip", "/deflate", "/br", "/zstd"):
        r = niquests.Session(disable_http3=True).get(tls.url(path), verify=CA, stream=True)
        compressed = int(r.headers["content-length"])
        data = r.content
        print(
            f"  {path}: Content-Encoding={r.headers.get('content-encoding')} wire(content-length)={compressed} decoded={len(data)} raw.tell()={r.raw.tell()}"
        )
    # chunked / no content-length: how to learn compressed size?
    chunked = lab.RawServer(
        lambda h, b, cn: (
            b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nTransfer-Encoding: chunked\r\n\r\n"
            + (lambda z: f"{len(z):x}\r\n".encode() + z + b"\r\n0\r\n\r\n")(
                gzip.compress(b"A" * 100000)
            )
        )
    )
    r = niquests.Session(disable_http3=True).get(chunked.url("/"), stream=True)
    n = 0
    for ch in r.iter_content(8192):
        n += len(ch)
    print(
        f"  chunked gzip (no Content-Length): decoded={n} raw.tell()={r.raw.tell()} (compressed bytes read from wire?)"
    )
    chunked.close()
    # w/o optional decoders
    code = (
        "import sys; sys.modules['brotli']=None; sys.modules['brotlicffi']=None; sys.modules['zstandard']=None\n"
        "import warnings; warnings.simplefilter('ignore')\n"
        "import niquests\n"
        f"c = {CA!r}\n"
        "for p in ('/gzip','/deflate','/br','/zstd'):\n"
        f"    try:\n"
        f"        r = niquests.Session(disable_http3=True).get('{tls.url('')}'+p, verify=c)\n"
        f"        print('   ', p, 'decoded', len(r.content), 'ok' if r.content[:3]==b'The' else 'NOT DECODED')\n"
        f"    except Exception as e: print('   ', p, '!!', type(e).__name__, str(e)[:100])\n"
        "print('    Accept-Encoding sent:', niquests.Session(disable_http3=True).get('"
        + tls.url("/echo")
        + "', verify=c).json()['headers'])\n"
    )
    print("  without brotli/zstandard packages (stdlib compression.zstd exists on 3.14):")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    print(out.stdout[:1500], out.stderr[-300:] if out.returncode else "")


# ----------------------------------------------------------------------------- item 10
def streaming_to_file() -> None:
    section("niquests item 10: stream to file with progress and size limit")
    size = 200_000_000
    limit = 30_000_000
    s = niquests.Session(disable_http3=True)
    with tempfile.TemporaryDirectory() as d:
        dest = Path(d) / "out.bin"
        r = s.get(tls.url(f"/stream?size={size}&chunk=262144"), verify=CA, stream=True)
        total = int(r.headers["content-length"])
        done = 0
        ticks = 0
        t0 = time.perf_counter()
        aborted = False
        with dest.open("wb") as f:
            for chunk in r.iter_content(chunk_size=262144):
                f.write(chunk)
                done += len(chunk)
                ticks += 1
                if done > limit:
                    aborted = True
                    r.close()
                    break
        dt = time.perf_counter() - t0
        print(
            f"  streamed {done / 1e6:.1f} MB of {total / 1e6:.0f} MB in {dt:.2f}s, progress ticks={ticks}, aborted at limit={aborted}, file={dest.stat().st_size / 1e6:.1f} MB"
        )
        print(f"  r.download_progress attr: {getattr(r, 'download_progress', None)}")
        r2 = s.get(tls.url("/echo"), verify=CA)
        print("  session still usable after abort:", r2.status_code)
    # full download throughput
    with tempfile.TemporaryDirectory() as d:
        r = s.get(tls.url("/stream?size=100000000&chunk=1048576"), verify=CA, stream=True)
        t0 = time.perf_counter()
        n = 0
        with (Path(d) / "f").open("wb") as f:
            for ch in r.iter_content(1 << 20):
                f.write(ch)
                n += len(ch)
        print(
            f"  full 100 MB over local TLS h2: {n / 1e6:.0f} MB in {time.perf_counter() - t0:.2f}s"
        )


# ----------------------------------------------------------------------------- item 12
def cookies() -> None:
    section("niquests item 12: built-in cookie handling off")
    rs = lab.RawServer(
        lambda h, b, cn: lab.http_response(
            b"ok", headers=[("Set-Cookie", "sid=abc; Path=/"), ("Set-Cookie", "x=1")]
        )
    )
    for label, sess in (
        ("default Session()", niquests.Session(disable_http3=True)),
        (
            "Session(allow_incoming_cookies=False)",
            niquests.Session(disable_http3=True, allow_incoming_cookies=False),
        ),
    ):
        n = len(rs.requests)
        sess.get(rs.url("/a"))
        r = sess.get(rs.url("/b"))
        second = rs.requests[n + 1].decode()
        print(
            f"  {label}: jar={len(sess.cookies)} cookies; 2nd request sent Cookie header: {'Cookie:' in second}; response.cookies={len(r.cookies)}"
        )
        print(f"      Set-Cookie still readable: {r.raw.headers.getlist('set-cookie')}")
    s = niquests.Session(disable_http3=True, allow_incoming_cookies=False)
    n = len(rs.requests)
    s.get(rs.url("/c"), headers={"Cookie": "manual=1; other=2"})
    print(
        "  manual Cookie header passes through:",
        [ln for ln in rs.requests[n].decode().split("\r\n") if ln.lower().startswith("cookie")],
    )
    s.get(rs.url("/c"), cookies={"fromparam": "1"})
    print(
        "  cookies= param also sends:",
        [ln for ln in rs.requests[-1].decode().split("\r\n") if ln.lower().startswith("cookie")],
    )
    rs.close()


# ----------------------------------------------------------------------------- item 13
URLS = [
    "/plain/path?a=1&b=2",
    "/a b/c?q=hello world",
    "/p%7Euser/%2f/%2F/%zz?x=%2f&y=%2F",
    "/é/ü?name=Zoë",
    "/a/../b/./c",
    "//double//slash//",
    "/x?arr[]=1&arr[]=2&pipe=a|b&caret=^&br={x}",
    "/q?",
    "/q?a=1#frag",
    "/semi;params;a=b?x=1",
    "/plus?x=a+b&y=a%20b",
]


def url_as_is() -> None:
    section("niquests item 13: URL as typed vs bytes on the wire (request-target)")
    rs = lab.RawServer()
    s = niquests.Session(disable_http3=True)
    for u in URLS:
        n = len(rs.requests)
        try:
            s.get(rs.url(u))
            line = rs.requests[n].split(b"\r\n")[0].decode("latin-1")
            sent = line.split(" ")[1]
            flag = "same" if sent == u else "CHANGED"
            print(f"  {u!r:50s} -> {sent!r}  [{flag}]")
        except Exception as e:  # noqa: BLE001
            print(f"  {u!r:50s} -> !! {type(e).__name__}: {str(e)[:100]}")
    # workaround attempts
    print("  workaround: prepare then overwrite prepared.url / path_url")
    for u in ("/a b/c?q=hello world", "/p%7Euser/%zz?x=%2f", "/a/../b/./c"):
        n = len(rs.requests)
        try:
            req = niquests.Request("GET", rs.url("/x"))
            prep = s.prepare_request(req)
            prep.url = rs.url(u)
            s.send(prep)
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
