"""Items 2 and 4: certificate trust (OS store, custom CA, verify=False) and client certs."""

import ssl
import sys

import httpx2
import lab
import niquests
import truststore
import wassima
from harness import section, t

c = lab.Certs()
https = lab.RawServer(ssl_ctx=c.server_ssl_context())
bad = lab.RawServer(ssl_ctx=c.server_ssl_context(bad=True))
mtls = lab.RawServer(ssl_ctx=c.server_ssl_context(require_client_cert=True))
wrongname = lab.RawServer(ssl_ctx=c.server_ssl_context(wrong_name=True))


def nq_get(url: str, **kw):
    with niquests.Session(disable_http3=True) as s:
        return s.get(url, **kw).status_code


def hx_get(url: str, verify=True, cert=None):
    with httpx2.Client(verify=verify, cert=cert) as cl:
        return cl.get(url).status_code


def store_info() -> None:
    section("OS store (read-only look)")
    roots = ssl.enum_certificates("ROOT")
    ca = ssl.enum_certificates("CA")
    print(f"  ssl.enum_certificates: ROOT={len(roots)} CA(intermediate)={len(ca)}")
    der = wassima.root_der_certificates()
    print(f"  wassima.root_der_certificates(): {len(der)} (niquests default trust source)")
    try:
        import certifi  # type: ignore[import-not-found]

        print("  certifi installed:", certifi.where())
    except ImportError:
        print("  certifi NOT installed (neither candidate needs it)")
    # How many OS roots are NOT in the Mozilla bundle -> corporate/enterprise roots.
    # We only count, we do not print names.


def niquests_part() -> None:
    section("niquests: server trust")
    url = https.url("/")
    t("default verify=True vs local CA (expect SSLError: CA not in OS store)", lambda: nq_get(url))
    t("verify=<ca.pem path>", lambda: nq_get(url, verify=str(c.ca_pem)))
    t("verify=<ca pem as str content>", lambda: nq_get(url, verify=c.ca_pem.read_text()))
    t("verify=<ca pem as bytes>", lambda: nq_get(url, verify=c.ca_pem.read_bytes()))
    t("verify=False", lambda: nq_get(url, verify=False))
    t(
        "verify=<other CA> (expect error)",
        lambda: (
            nq_get(url, verify=str(c.ca_pem))
            if False
            else nq_get(bad.url("/"), verify=str(c.ca_pem))
        ),
    )
    t(
        "wrong hostname (cert has no 127.0.0.2... connect via 'wrongname' cert) verify=ca",
        lambda: nq_get(wrongname.url("/"), verify=str(c.ca_pem)),
    )
    t("wrong hostname + verify=False", lambda: nq_get(wrongname.url("/"), verify=False))
    t(
        "session-level verify",
        lambda: niquests.Session(disable_http3=True, verify=str(c.ca_pem)).get(url).status_code,
    )

    section("niquests: client certificates (mTLS)")
    n0 = len(mtls.conns)
    t("no client cert (expect failure)", lambda: nq_get(mtls.url("/"), verify=str(c.ca_pem)))
    t(
        "cert=(crt,key)",
        lambda: nq_get(
            mtls.url("/"), verify=str(c.ca_pem), cert=(str(c.client_crt), str(c.client_key))
        ),
    )
    t(
        "cert=(crt,enc key,password)",
        lambda: nq_get(
            mtls.url("/"),
            verify=str(c.ca_pem),
            cert=(str(c.client_crt), str(c.client_key_enc), lab.KEY_PASSWORD.decode()),
        ),
    )
    t(
        "cert=(crt,enc key, WRONG password) (expect error)",
        lambda: nq_get(
            mtls.url("/"),
            verify=str(c.ca_pem),
            cert=(str(c.client_crt), str(c.client_key_enc), "wrong"),
        ),
    )
    t(
        "cert=combined pem path (crt+key in one file)",
        lambda: nq_get(mtls.url("/"), verify=str(c.ca_pem), cert=_combined()),
    )
    t(
        "cert=(crt PEM text, key PEM text) in memory",
        lambda: nq_get(
            mtls.url("/"),
            verify=str(c.ca_pem),
            cert=(c.client_crt.read_text(), c.client_key.read_text()),
        ),
    )
    t(
        "PFX direct: cert=<file.pfx>",
        lambda: nq_get(mtls.url("/"), verify=str(c.ca_pem), cert=str(c.client_pfx)),
    )
    t(
        "PFX via cryptography -> in-memory PEM (workaround)",
        lambda: nq_get(
            mtls.url("/"), verify=str(c.ca_pem), cert=tuple(b.decode() for b in _pfx_to_pem_bytes())
        ),
    )
    seen = [x.peer_cert["subject"] for x in mtls.conns[n0:] if x.peer_cert]
    print(
        "  server saw client cert subjects:", len(seen), "of", len(mtls.conns) - n0, "connections"
    )


def _combined() -> str:
    p = c.dir / "client.combined.pem"
    p.write_text(c.client_crt.read_text() + c.client_key.read_text())
    return str(p)


def _pfx_to_pem_bytes() -> tuple[bytes, bytes]:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs12

    key, cert, _ = pkcs12.load_key_and_certificates(c.client_pfx.read_bytes(), lab.PFX_PASSWORD)
    return (
        cert.public_bytes(serialization.Encoding.PEM),
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )


def httpx_part() -> None:
    section("httpx2 + truststore: server trust")
    url = https.url("/")
    ts = lambda: truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # noqa: E731
    t("default verify=True (certifi? / env) vs local CA (expect error)", lambda: hx_get(url))
    t(
        "truststore ctx vs local CA (expect error: not in OS store)",
        lambda: hx_get(url, verify=ts()),
    )

    def ts_plus_ca():
        ctx = ts()
        ctx.load_verify_locations(cafile=str(c.ca_pem))
        return hx_get(url, verify=ctx)

    t("truststore ctx + load_verify_locations(local CA) (extra CA honoured?)", ts_plus_ca)
    t("verify=<ca.pem path>", lambda: hx_get(url, verify=str(c.ca_pem)))

    def stdlib_os_plus_ca():
        ctx = ssl.create_default_context()  # stdlib; on Windows loads ROOT+CA stores itself
        ctx.load_verify_locations(cafile=str(c.ca_pem))
        return hx_get(url, verify=ctx)

    t("stdlib ssl.create_default_context() (Windows: OS roots) + local CA", stdlib_os_plus_ca)
    t("verify=False", lambda: hx_get(url, verify=False))
    t("verify=<other CA> (expect error)", lambda: hx_get(bad.url("/"), verify=str(c.ca_pem)))
    t(
        "wrong hostname verify=ca (expect error)",
        lambda: hx_get(wrongname.url("/"), verify=str(c.ca_pem)),
    )
    t("wrong hostname verify=False", lambda: hx_get(wrongname.url("/"), verify=False))
    t("truststore ctx + wrong hostname + ca (expect error)", lambda: _ts_wrong())

    section("httpx2: client certificates (mTLS)")
    n0 = len(mtls.conns)

    def ctx_with(cert, key=None, pw=None):
        ctx = ssl.create_default_context(cafile=str(c.ca_pem))
        ctx.load_cert_chain(cert, key, pw)
        return ctx

    t("no client cert (expect failure)", lambda: hx_get(mtls.url("/"), verify=str(c.ca_pem)))
    t(
        "cert=(crt,key) + verify=ctx(ca)",
        lambda: hx_get(
            mtls.url("/"),
            verify=ssl.create_default_context(cafile=str(c.ca_pem)),
            cert=(str(c.client_crt), str(c.client_key)),
        ),
    )
    t(
        "cert=(crt,enc key,password) + verify=ctx(ca)",
        lambda: hx_get(
            mtls.url("/"),
            verify=ssl.create_default_context(cafile=str(c.ca_pem)),
            cert=(str(c.client_crt), str(c.client_key_enc), lab.KEY_PASSWORD.decode()),
        ),
    )
    t(
        "ctx.load_cert_chain(crt, enc key, password)",
        lambda: hx_get(
            mtls.url("/"),
            verify=ctx_with(str(c.client_crt), str(c.client_key_enc), lab.KEY_PASSWORD.decode()),
        ),
    )
    t(
        "ctx.load_cert_chain wrong password (expect error)",
        lambda: hx_get(
            mtls.url("/"), verify=ctx_with(str(c.client_crt), str(c.client_key_enc), "wrong")
        ),
    )
    t("truststore ctx + load_cert_chain(client)", lambda: _ts_client())
    t("PFX direct (no API) -> via cryptography temp PEM + load_cert_chain", lambda: _pfx_httpx())
    seen = [x.peer_cert["subject"] for x in mtls.conns[n0:] if x.peer_cert]
    print(
        "  server saw client cert subjects:", len(seen), "of", len(mtls.conns) - n0, "connections"
    )


def _ts_wrong():
    ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cafile=str(c.ca_pem))
    return hx_get(wrongname.url("/"), verify=ctx)


def _ts_client():
    ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_cert_chain(str(c.client_crt), str(c.client_key))
    ctx.load_verify_locations(cafile=str(c.ca_pem))
    return hx_get(mtls.url("/"), verify=ctx)


def _pfx_httpx():
    import tempfile
    from pathlib import Path

    crt, key = _pfx_to_pem_bytes()
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "c.pem").write_bytes(crt)
        (Path(d) / "k.pem").write_bytes(key)
        ctx = ssl.create_default_context(cafile=str(c.ca_pem))
        ctx.load_cert_chain(str(Path(d) / "c.pem"), str(Path(d) / "k.pem"))
    return hx_get(mtls.url("/"), verify=ctx)


if __name__ == "__main__":
    store_info()
    niquests_part()
    httpx_part()
    for s in (https, bad, mtls, wrongname):
        s.close()
    sys.stdout.flush()
