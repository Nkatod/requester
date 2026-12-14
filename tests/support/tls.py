"""Throw-away TLS material for tests: a CA, a server certificate and a client certificate.

Everything is generated with ``trustme`` and written to a directory the caller owns.
The server certificate is valid for ``localhost``, ``127.0.0.1`` and ``::1``.
"""

from dataclasses import dataclass
from pathlib import Path

import trustme
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12

CLIENT_COMMON_NAME = "requester-test-client"
CLIENT_PFX_PASSWORD = "requester-test"


@dataclass(slots=True, frozen=True)
class TlsMaterial:
    """Paths of generated certificates (all PEM unless noted)."""

    ca_path: Path
    server_cert_path: Path
    server_key_path: Path
    client_cert_path: Path
    client_key_path: Path
    client_pfx_path: Path  # PKCS#12, protected by ``client_pfx_password``
    client_pfx_password: str = CLIENT_PFX_PASSWORD


def build_tls_material(directory: Path) -> TlsMaterial:
    """Generate a CA plus server and client certificates into ``directory``."""
    directory.mkdir(parents=True, exist_ok=True)
    ca = trustme.CA()
    server = ca.issue_cert("localhost", "127.0.0.1", "::1")
    client = ca.issue_cert("client@requester.test", common_name=CLIENT_COMMON_NAME)

    ca_path = directory / "ca.pem"
    server_cert_path = directory / "server.pem"
    server_key_path = directory / "server.key"
    client_cert_path = directory / "client.pem"
    client_key_path = directory / "client.key"
    client_pfx_path = directory / "client.pfx"

    ca.cert_pem.write_to_path(ca_path)
    server.cert_chain_pems[0].write_to_path(server_cert_path)
    server.private_key_pem.write_to_path(server_key_path)
    client.cert_chain_pems[0].write_to_path(client_cert_path)
    client.private_key_pem.write_to_path(client_key_path)

    key = serialization.load_pem_private_key(client.private_key_pem.bytes(), password=None)
    cert = x509.load_pem_x509_certificate(client.cert_chain_pems[0].bytes())
    ca_cert = x509.load_pem_x509_certificate(ca.cert_pem.bytes())
    pfx = pkcs12.serialize_key_and_certificates(
        name=CLIENT_COMMON_NAME.encode(),
        key=key,
        cert=cert,
        cas=[ca_cert],
        encryption_algorithm=serialization.BestAvailableEncryption(CLIENT_PFX_PASSWORD.encode()),
    )
    client_pfx_path.write_bytes(pfx)

    return TlsMaterial(
        ca_path=ca_path,
        server_cert_path=server_cert_path,
        server_key_path=server_key_path,
        client_cert_path=client_cert_path,
        client_key_path=client_key_path,
        client_pfx_path=client_pfx_path,
    )
