"""niquests items 5 (timings / network info) and 6 (HTTP/2, forced 1.1, HTTP/3 off)."""

import time

import lab
import niquests
from harness import section, t

c = lab.Certs()
h2srv = lab.AsgiServer(ssl_files=(c.server_crt, c.server_key))  # h1+h2 via ALPN
h1_tls = lab.RawServer(ssl_ctx=c.server_ssl_context(alpn=["http/1.1"]))
raw_slow = lab.RawServer(lambda h, b, cn: lab.http_response(b"x" * 10))
CA = str(c.ca_pem)


def ms(td) -> float | None:
    return None if td is None else round(td.total_seconds() * 1000, 2)


def describe(r: niquests.Response, started: float, label: str) -> None:
    ci = r.conn_info
    elapsed = ms(r.elapsed)
    parts = {
        "dns": ms(ci.resolution_latency),
        "tcp(established)": ms(ci.established_latency),
        "tls": ms(ci.tls_handshake_latency),
        "request_sent": ms(ci.request_sent_latency),
        "elapsed(req->headers)": elapsed,
    }
    known = sum(v for k, v in parts.items() if k != "elapsed(req->headers)" and v)
    waiting = round(elapsed - known, 2) if elapsed is not None else None
    print(f"  {label}: {parts} -> derived waiting(TTFB)~{waiting} ms")
    print(
        f"     http_version={r.http_version} dest={ci.destination_address} tls={ci.tls_version} "
        f"cipher={ci.cipher} cert_subject={ci.certificate_dict and ci.certificate_dict.get('subject')} "
        f"san={ci.certificate_dict and ci.certificate_dict.get('subjectAltName')} "
        f"issuer_cert={bool(ci.issuer_certificate_der)}"
    )


def timings() -> None:
    section("niquests item 5: timings & connection info (HTTPS h2, 200ms server delay)")
    s = niquests.Session(disable_http3=True)
    t0 = time.perf_counter()
    r = s.get(h2srv.url("/slow?delay=0.2"), verify=CA, stream=True)
    t_headers = time.perf_counter() - t0
    local = None
    try:
        local = r.raw.connection.sock.getsockname()
    except Exception as e:  # noqa: BLE001
        local = f"!! {type(e).__name__}"
    describe(r, t0, "first request (new connection)")
    print(
        f"     local_address via r.raw.connection.sock.getsockname() = {local} (h2: {r.http_version})"
    )
    t1 = time.perf_counter()
    body = r.content
    print(
        f"     download phase measured by us (headers->body): {(time.perf_counter() - t1) * 1000:.2f} ms, body={len(body)}"
    )
    print(f"     wall time to headers measured by us: {t_headers * 1000:.1f} ms")
    t0 = time.perf_counter()
    r = s.get(h2srv.url("/slow?delay=0.2"), verify=CA)
    describe(r, t0, "second request (reused connection)")

    section("niquests item 5: HTTP/1.1 TLS + plain HTTP (local addr, reuse)")
    s = niquests.Session(disable_http3=True)
    r = s.get(h1_tls.url("/"), verify=CA, stream=True)
    describe(r, 0, "https/1.1 first")
    try:
        print("     local addr:", r.raw.connection.sock.getsockname())
    except Exception as e:  # noqa: BLE001
        print("     local addr: !!", type(e).__name__, e)
    r.content
    r = s.get(h1_tls.url("/"), verify=CA)
    describe(r, 0, "https/1.1 second (reuse)")
    print("     connections seen by server:", len(h1_tls.conns), "requests:", len(h1_tls.requests))
    r = niquests.Session(disable_http3=True).get(raw_slow.url("/"))
    describe(r, 0, "plain http")

    section("niquests item 5: DNS timing with a real name lookup (localhost)")
    r = niquests.Session(disable_http3=True).get(f"http://localhost:{raw_slow.port}/")
    describe(r, 0, "http://localhost")

    section("niquests item 5: hooks available for exact phase events")
    print(
        "  hook names:",
        niquests.hooks.HOOKS if hasattr(niquests.hooks, "HOOKS") else dir(niquests.hooks),
    )


def http2() -> None:
    section("niquests item 6: HTTP/2 ALPN, forced HTTP/1.1, HTTP/3 off")
    t(
        "default over TLS (ALPN) -> http_version",
        lambda: (
            niquests.Session(disable_http3=True).get(h2srv.url("/echo"), verify=CA).http_version
        ),
    )
    t(
        "server saw",
        lambda: (
            niquests.Session(disable_http3=True)
            .get(h2srv.url("/echo"), verify=CA)
            .json()["http_version"]
        ),
    )
    t(
        "disable_http2=True -> http_version",
        lambda: (
            niquests.Session(disable_http2=True, disable_http3=True)
            .get(h2srv.url("/echo"), verify=CA)
            .http_version
        ),
    )
    t(
        "disable_http2=True server saw",
        lambda: (
            niquests.Session(disable_http2=True, disable_http3=True)
            .get(h2srv.url("/echo"), verify=CA)
            .json()["http_version"]
        ),
    )
    t(
        "disable_http1=True (h2 only) -> http_version",
        lambda: (
            niquests.Session(disable_http1=True, disable_http3=True)
            .get(h2srv.url("/echo"), verify=CA)
            .http_version
        ),
    )
    t(
        "h1-only TLS server (ALPN http/1.1) default -> http_version",
        lambda: niquests.Session(disable_http3=True).get(h1_tls.url("/"), verify=CA).http_version,
    )
    t(
        "plain http (no TLS) -> http_version (h2c not attempted)",
        lambda: niquests.Session(disable_http3=True).get(raw_slow.url("/")).http_version,
    )
    t(
        "default Session() (HTTP/3 not disabled) against local h2 server",
        lambda: niquests.Session().get(h2srv.url("/echo"), verify=CA).http_version,
    )
    t(
        "Alt-Svc advertised? (server did not send; h3 only used on Alt-Svc/DNS HTTPS RR) -> http_version",
        lambda: (
            niquests.Session(disable_http3=True).get(h2srv.url("/echo"), verify=CA).http_version
        ),
    )
    t(
        "HTTP/2 response header names lower-case (server sends mixed)",
        lambda: list(
            niquests.Session(disable_http3=True)
            .get(h2srv.url("/echo"), verify=CA)
            .raw.headers.keys()
        ),
    )
    t(
        "HTTP/2 multiplexed=False default; concurrent requests on one h2 conn",
        lambda: _h2_parallel(),
    )


def _h2_parallel():
    import concurrent.futures as cf

    s = niquests.Session(disable_http3=True)
    s.get(h2srv.url("/echo"), verify=CA)
    before = len(h2srv.lt.loop._ready) if False else None  # noqa: F841
    with cf.ThreadPoolExecutor(4) as ex:
        rs = list(ex.map(lambda i: s.get(h2srv.url(f"/slow?delay=0.2&i={i}"), verify=CA), range(4)))
    return [r.http_version for r in rs]


if __name__ == "__main__":
    timings()
    http2()
    for srv in (h2srv, h1_tls, raw_slow):
        srv.close()
