"""SSL contexts for the transport.

Verification uses the operating system trust store through ``truststore`` (corporate CAs just
work); with verification off nothing is checked. ``keylog_filename`` is always reset: Python's
``ssl.create_default_context`` honours ``SSLKEYLOGFILE`` (some antivirus products set it) and
writing TLS session keys to disk would break the "no secrets in files" rule.

T-013b adds extra CA files and client certificates here.
"""

import ssl

import truststore

from .options import TransportOptions

__all__ = ["build_ssl_context"]


def build_ssl_context(options: TransportOptions) -> ssl.SSLContext:
    """Create the client-side context for ``options`` (one per connection pool)."""
    context: ssl.SSLContext
    if options.verify_ssl:
        context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    else:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    context.keylog_filename = None  # type: ignore[assignment]  # typeshed lacks "| None"
    return context
