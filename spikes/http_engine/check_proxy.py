"""Item 3: proxies - system (registry via urllib), env vars, explicit, Basic auth, NO_PROXY, 407.

Only local sockets are used. The Windows registry is only READ.
"""

import os
import subprocess
import sys
import urllib.request

import httpx2
import lab
import niquests
from harness import section, t

if sys.platform == "win32":
    import winreg


def read_system_settings() -> None:
    section("what this machine has (read-only)")
    print(
        "  urllib.request.getproxies():",
        {k: _mask(v) for k, v in urllib.request.getproxies().items()},
    )
    if sys.platform != "win32":
        return
    key = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
        for name in ("ProxyEnable", "ProxyServer", "ProxyOverride", "AutoConfigURL", "AutoDetect"):
            try:
                val, _ = winreg.QueryValueEx(k, name)
                print(
                    f"  HKCU Internet Settings\\{name}: {'<set>' if name in ('ProxyServer', 'AutoConfigURL') and val else val!r}"
                )
            except FileNotFoundError:
                print(f"  HKCU Internet Settings\\{name}: <absent>")
    out = subprocess.run(
        ["netsh", "winhttp", "show", "proxy"], capture_output=True, text=True
    ).stdout
    print("  netsh winhttp show proxy:", " ".join(out.split())[:160])


def _mask(v: str) -> str:
    return "<set>" if v else v


app = lab.RawServer(lambda h, b, c: lab.http_response(b"direct-ok"))
c = lab.Certs()
tls_app = lab.RawServer(
    lambda h, b, c_: lab.http_response(b"tls-direct-ok"), ssl_ctx=c.server_ssl_context()
)
URL = app.url("/hello")
TLS_URL = tls_app.url("/hello")


def nq(url, **kw):
    with niquests.Session(disable_http3=True) as s:
        r = s.get(url, **kw)
        return r.status_code, r.text[:20]


def hx(url, *, verify=True, **client_kw):
    with httpx2.Client(verify=verify, **client_kw) as cl:
        r = cl.get(url)
        return r.status_code, r.text[:20]


def run_case(title, px: lab.Proxy, fn):
    n = len(px.log)
    r = t(title, fn)
    print(f"      proxy saw: {px.log[n:]}")
    return r


def explicit_and_auth() -> None:
    section("explicit proxy (plain HTTP target + HTTPS target via CONNECT)")
    px = lab.Proxy()
    ca = str(c.ca_pem)
    run_case("niquests proxies= http", px, lambda: nq(URL, proxies={"http": px.url}))
    run_case(
        "niquests proxies= https (CONNECT)",
        px,
        lambda: nq(TLS_URL, proxies={"https": px.url}, verify=ca),
    )
    run_case("httpx2 proxy= http", px, lambda: hx(URL, proxy=px.url))
    run_case("httpx2 proxy= https (CONNECT)", px, lambda: hx(TLS_URL, proxy=px.url, verify=ca))
    px.close()

    section("proxy with Basic auth (user:pass in proxy URL)")
    px = lab.Proxy(auth=("alice", "s3cret"))
    good = f"http://alice:s3cret@127.0.0.1:{px.port}"
    bad = f"http://alice:WRONG@127.0.0.1:{px.port}"
    run_case("niquests good creds http", px, lambda: nq(URL, proxies={"http": good}))
    run_case(
        "niquests good creds https/CONNECT",
        px,
        lambda: nq(TLS_URL, proxies={"https": good}, verify=ca),
    )
    run_case(
        "niquests no creds (expect 407/ProxyError)", px, lambda: nq(URL, proxies={"http": px.url})
    )
    run_case(
        "niquests wrong creds (expect 407/ProxyError)", px, lambda: nq(URL, proxies={"http": bad})
    )
    run_case(
        "niquests https wrong creds", px, lambda: nq(TLS_URL, proxies={"https": bad}, verify=ca)
    )
    run_case("httpx2 good creds http", px, lambda: hx(URL, proxy=good))
    run_case("httpx2 good creds https/CONNECT", px, lambda: hx(TLS_URL, proxy=good, verify=ca))
    run_case(
        "httpx2 httpx2.Proxy(url, auth=(u,p))",
        px,
        lambda: hx(URL, proxy=httpx2.Proxy(px.url, auth=("alice", "s3cret"))),
    )
    run_case("httpx2 no creds (expect 407/ProxyError)", px, lambda: hx(URL, proxy=px.url))
    run_case("httpx2 wrong creds https", px, lambda: hx(TLS_URL, proxy=bad, verify=ca))
    px.close()

    section(
        "proxy answering 407 with NTLM / Negotiate challenge (no library implements the handshake)"
    )
    for scheme in ("NTLM", "Negotiate"):
        px = lab.Proxy(auth=("x", "y"), challenge=scheme)
        run_case(f"niquests vs {scheme} challenge", px, lambda: nq(URL, proxies={"http": px.url}))
        run_case(f"httpx2 vs {scheme} challenge", px, lambda: hx(URL, proxy=px.url))
        px.close()


def env_vars() -> None:
    section("environment variables (trust_env=True default in both)")
    px = lab.Proxy()
    saved = {k: os.environ.get(k) for k in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY")}
    ca = str(c.ca_pem)
    try:
        run_case("niquests no env set (first request primes the cache)", px, lambda: nq(URL))
        os.environ["HTTP_PROXY"] = os.environ["HTTPS_PROXY"] = px.url
        run_case(
            "niquests env set AFTER first request (lru_cache on getproxies -> ignored?)",
            px,
            lambda: nq(URL),
        )
        _clear_niquests_cache()
        run_case("niquests HTTP_PROXY/HTTPS_PROXY -> http (after cache_clear)", px, lambda: nq(URL))
        run_case("niquests HTTP_PROXY/HTTPS_PROXY -> https", px, lambda: nq(TLS_URL, verify=ca))
        run_case("niquests trust_env=False (expect direct)", px, lambda: _nq_no_env())
        run_case("httpx2 HTTP_PROXY/HTTPS_PROXY -> http", px, lambda: hx(URL))
        run_case("httpx2 HTTP_PROXY/HTTPS_PROXY -> https", px, lambda: hx(TLS_URL, verify=ca))
        run_case("httpx2 trust_env=False (expect direct)", px, lambda: hx(URL, trust_env=False))
        os.environ["NO_PROXY"] = "127.0.0.1"
        _clear_niquests_cache()
        run_case("niquests NO_PROXY=127.0.0.1 (expect direct)", px, lambda: nq(URL))
        run_case("httpx2 NO_PROXY=127.0.0.1 (expect direct)", px, lambda: hx(URL))
        os.environ["NO_PROXY"] = "localhost"
        _clear_niquests_cache()
        run_case(
            "niquests NO_PROXY=localhost, target 127.0.0.1 (expect via proxy)", px, lambda: nq(URL)
        )
        run_case(
            "httpx2 NO_PROXY=localhost, target 127.0.0.1 (expect via proxy)", px, lambda: hx(URL)
        )
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    px.close()


def _clear_niquests_cache() -> None:
    import niquests.utils as u

    u.getproxies.cache_clear()  # type: ignore[attr-defined]
    u.getproxies_environment.cache_clear()  # type: ignore[attr-defined]


def _nq_no_env():
    with niquests.Session(disable_http3=True) as s:
        s.trust_env = False
        r = s.get(URL)
        return r.status_code, r.text[:20]


def system_proxy_path() -> None:
    section(
        "system proxy path: does each lib consult urllib.request.getproxies() (= Windows registry)?"
    )
    px = lab.Proxy()
    orig_reg, orig_bypass = urllib.request.getproxies_registry, urllib.request.proxy_bypass_registry
    urllib.request.getproxies_registry = lambda: {"http": px.url, "https": px.url}  # type: ignore[attr-defined]
    urllib.request.proxy_bypass_registry = lambda host: False  # type: ignore[attr-defined]
    _clear_niquests_cache()
    try:
        run_case("niquests (simulated registry proxy)", px, lambda: nq(URL))
        run_case("httpx2 (simulated registry proxy)", px, lambda: hx(URL))
    finally:
        urllib.request.getproxies_registry = orig_reg  # type: ignore[attr-defined]
        urllib.request.proxy_bypass_registry = orig_bypass  # type: ignore[attr-defined]
        _clear_niquests_cache()
    px.close()
    print(
        "  (the real registry is read by urllib.request.getproxies_registry; ProxyOverride -> proxy_bypass_registry)"
    )
    print("  explicit per-request proxy bypass:")
    px = lab.Proxy()
    run_case(
        "niquests proxies={'http': px, 'no': '127.0.0.1'}",
        px,
        lambda: nq(URL, proxies={"http": px.url, "no": "127.0.0.1"}),
    )
    run_case(
        "httpx2 mounts={'all://127.0.0.1': None, 'http://': Transport(proxy)}",
        px,
        lambda: hx(
            URL, mounts={"http://": httpx2.HTTPTransport(proxy=px.url), "all://127.0.0.1": None}
        ),
    )
    px.close()


if __name__ == "__main__":
    read_system_settings()
    explicit_and_auth()
    env_vars()
    system_proxy_path()
    app.close()
    tls_app.close()
