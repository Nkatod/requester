"""httpx2 items 5 (timings via trace extension / network_stream) and 6 (HTTP/2)."""

import ssl
import time

import httpx2
import lab
from harness import section, t

c = lab.Certs()
h2srv = lab.AsgiServer(ssl_files=(c.server_crt, c.server_key))
h1_tls = lab.RawServer(ssl_ctx=c.server_ssl_context(alpn=["http/1.1"]))
raw_plain = lab.RawServer(lambda h, b, cn: lab.http_response(b"x" * 10))
CTX = ssl.create_default_context(cafile=str(c.ca_pem))


def phases(events: list[tuple[str, float]]) -> dict[str, float]:
    """Turn trace events into phase durations (ms)."""
    ts = dict(events)
    out: dict[str, float] = {}

    def span(label: str, a: str, b: str) -> None:
        if a in ts and b in ts:
            out[label] = round((ts[b] - ts[a]) * 1000, 2)

    span(
        "tcp(connect_tcp, includes DNS)",
        "connection.connect_tcp.started",
        "connection.connect_tcp.complete",
    )
    span("tls", "connection.start_tls.started", "connection.start_tls.complete")
    for proto in ("http11", "http2"):
        span(
            "request_headers_sent",
            f"{proto}.send_request_headers.started",
            f"{proto}.send_request_headers.complete",
        )
        span(
            "request_body_sent",
            f"{proto}.send_request_body.started",
            f"{proto}.send_request_body.complete",
        )
        span(
            "waiting(TTFB)",
            f"{proto}.send_request_body.complete",
            f"{proto}.receive_response_headers.complete",
        )
        span(
            "download",
            f"{proto}.receive_response_body.started",
            f"{proto}.receive_response_body.complete",
        )
    return out


def one(client: httpx2.Client, url: str, label: str, **kw):
    events: list[tuple[str, float]] = []

    def trace(name: str, info: dict) -> None:
        events.append((name, time.perf_counter()))

    t0 = time.perf_counter()
    with client.stream("GET", url, extensions={"trace": trace}, **kw) as r:
        t_headers = time.perf_counter() - t0
        ns = r.extensions.get("network_stream")
        info: dict = {}
        if ns is not None:
            sslobj = ns.get_extra_info("ssl_object")
            info = {
                "server_addr": ns.get_extra_info("server_addr"),
                "client_addr": ns.get_extra_info("client_addr"),
                "tls": sslobj.version() if sslobj else None,
                "cipher": sslobj.cipher()[0] if sslobj else None,
                "alpn": sslobj.selected_alpn_protocol() if sslobj else None,
                "peer_cert_subject": sslobj.getpeercert() and sslobj.getpeercert().get("subject")
                if sslobj
                else None,
                "peer_cert_san": sslobj.getpeercert().get("subjectAltName") if sslobj else None,
                "peer_cert_der": bool(sslobj.getpeercert(True)) if sslobj else None,
            }
        r.read()
    print(f"  {label}: http_version={r.http_version} headers_after={t_headers * 1000:.1f} ms")
    print(f"     phases: {phases(events)}")
    print(f"     events: {[e for e, _ in events][:30]}") if label.startswith("first") else None
    print(f"     net: {info}")
    return r


def timings() -> None:
    section("httpx2 item 5: timings via extensions['trace'] + network_stream")
    with httpx2.Client(verify=CTX, http2=True) as cl:
        one(cl, h2srv.url("/slow?delay=0.2"), "first (h2, new conn)")
        one(cl, h2srv.url("/slow?delay=0.2"), "second (h2, reused)")
    with httpx2.Client(verify=CTX) as cl:
        one(cl, h1_tls.url("/"), "first https/1.1")
        one(cl, h1_tls.url("/"), "second https/1.1 (reuse)")
        print("     server saw connections:", len(h1_tls.conns), "requests:", len(h1_tls.requests))
    with httpx2.Client() as cl:
        one(cl, raw_plain.url("/"), "plain http")
        t0 = time.perf_counter()
        one(cl, f"http://localhost:{raw_plain.port}/", "http://localhost (DNS + ::1 fallback)")
    print("  DNS as separate phase: not exposed by httpcore2 (connect_tcp includes getaddrinfo);")
    print("     options: custom network backend wrapper timing getaddrinfo, or resolve ourselves.")


def http2() -> None:
    section("httpx2 item 6: HTTP/2, forced 1.1")
    t(
        "http2=True over TLS (ALPN) -> http_version",
        lambda: httpx2.Client(verify=CTX, http2=True).get(h2srv.url("/echo")).http_version,
    )
    t(
        "default (http2=False) -> http_version",
        lambda: httpx2.Client(verify=CTX).get(h2srv.url("/echo")).http_version,
    )
    t(
        "http2=True server saw",
        lambda: (
            httpx2.Client(verify=CTX, http2=True).get(h2srv.url("/echo")).json()["http_version"]
        ),
    )
    t(
        "http2=True against h1-only TLS server (ALPN http/1.1)",
        lambda: httpx2.Client(verify=CTX, http2=True).get(h1_tls.url("/")).http_version,
    )
    t(
        "http2=True, http1=False against h2 server",
        lambda: (
            httpx2.Client(verify=CTX, http2=True, http1=False).get(h2srv.url("/echo")).http_version
        ),
    )
    t(
        "http2=True on plain http (no h2c upgrade)",
        lambda: httpx2.Client(http2=True).get(raw_plain.url("/")).http_version,
    )
    t(
        "HTTP/3: not supported at all (nothing to disable)",
        lambda: hasattr(httpx2, "HTTP3") or "no HTTP/3 API",
    )
    t(
        "h2 response header names",
        lambda: list(httpx2.Client(verify=CTX, http2=True).get(h2srv.url("/echo")).headers.keys()),
    )


if __name__ == "__main__":
    timings()
    http2()
    for s in (h2srv, h1_tls, raw_plain):
        s.close()
