"""Transport options (docs/BACKLOG.md T-013, docs/DATA_MODEL.md sections 2.7 and 2.10).

:class:`TransportOptions` is an immutable value object built from the application settings and
the per-request settings. It carries everything the transport needs, including secrets that live
in the keyring (client certificate passphrases, the proxy password); those fields are excluded
from ``repr``.

Implementation status: T-013a honours ``timeout_ms``, ``connect_timeout_ms``,
``read_timeout_ms``, ``verify_ssl``, ``max_response_size``, ``http_version`` and ``encode_url``.
The remaining groups (redirects, CA files, client certificates, proxy, ``download_to``) are part
of the structure already but are honoured by T-013b; until then they are accepted and ignored.
"""

from dataclasses import dataclass, field
from pathlib import Path

from ..models import AppSettings, HttpVersion, RequestSettings

__all__ = ["ClientCertOption", "ProxyOptions", "TransportOptions"]

_MB = 1024 * 1024


@dataclass(slots=True, frozen=True)
class ProxyOptions:
    """An explicit proxy (the custom proxy of the settings) or the resolved system/env one."""

    url: str  # "http://host:port" - never contains credentials
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    bypass: tuple[str, ...] = ()


@dataclass(slots=True, frozen=True)
class ClientCertOption:
    """A client certificate for ``host[:port]`` (``port`` ``None`` = any port)."""

    host: str
    port: int | None = None
    crt_path: str | None = None
    key_path: str | None = None
    pfx_path: str | None = None
    passphrase: str | None = field(default=None, repr=False)


@dataclass(slots=True, frozen=True)
class TransportOptions:
    """Everything that influences how one request is sent.

    Times are in milliseconds, ``0`` means "no limit". ``max_response_size`` is in bytes
    (``0`` = no limit) and applies to the decompressed body.
    """

    # timeouts
    timeout_ms: int = 0  # total (wall clock) time of the whole exchange
    connect_timeout_ms: int = 0
    read_timeout_ms: int = 0  # max silence while waiting for response bytes
    # TLS
    verify_ssl: bool = True
    use_os_trust_store: bool = True  # T-013b
    ca_files: tuple[str, ...] = ()  # T-013b
    client_certs: tuple[ClientCertOption, ...] = field(default=(), repr=False)  # T-013b
    # protocol
    http_version: HttpVersion = "auto"
    encode_url: bool = (
        True  # False: the URL goes on the wire as written (only unsafe chars escaped)
    )
    # response
    max_response_size: int = 0
    download_to: Path | None = None  # T-013b
    # redirects (T-013b; T-013a never follows redirects)
    follow_redirects: bool = False
    max_redirects: int = 10
    follow_original_method: bool = False
    follow_authorization_header: bool = False
    remove_referer_on_redirect: bool = False
    # proxy (T-013b)
    use_system_proxy: bool = False
    respect_env_proxy: bool = False
    proxy: ProxyOptions | None = None

    @classmethod
    def from_settings(
        cls,
        app: AppSettings | None = None,
        request: RequestSettings | None = None,
        *,
        download_to: Path | None = None,
    ) -> TransportOptions:
        """Merge application settings with per-request settings (``None`` = take the app value)."""
        app = app or AppSettings()
        request = request or RequestSettings()
        general = app.general
        timeout_ms = (
            general.request_timeout_ms if request.timeout_ms is None else request.timeout_ms
        )
        verify = general.verify_ssl if request.verify_ssl is None else request.verify_ssl
        follow = (
            general.follow_redirects
            if request.follow_redirects is None
            else request.follow_redirects
        )
        proxy_settings = app.proxy
        proxy: ProxyOptions | None = None
        if proxy_settings.custom_enabled and proxy_settings.custom_host:
            proxy = ProxyOptions(
                url=f"http://{proxy_settings.custom_host}:{proxy_settings.custom_port}",
                username=(
                    proxy_settings.custom_username if proxy_settings.custom_auth_enabled else None
                ),
                bypass=tuple(proxy_settings.bypass),
            )
        certs = app.certificates
        return cls(
            timeout_ms=timeout_ms,
            verify_ssl=verify,
            use_os_trust_store=certs.use_os_trust_store,
            ca_files=tuple(certs.extra_ca_files),
            client_certs=tuple(
                ClientCertOption(c.host, c.port, c.crt_path, c.key_path, c.pfx_path)
                for c in certs.client_certs
            ),
            http_version=request.http_version,
            encode_url=request.encode_url,
            max_response_size=general.max_response_size_mb * _MB,
            download_to=download_to,
            follow_redirects=follow,
            max_redirects=request.max_redirects,
            follow_original_method=request.follow_original_method,
            follow_authorization_header=request.follow_authorization_header,
            remove_referer_on_redirect=request.remove_referer_on_redirect,
            use_system_proxy=proxy_settings.use_system_proxy,
            respect_env_proxy=proxy_settings.respect_env_vars,
            proxy=proxy,
        )

    def connection_key(self) -> tuple[object, ...]:
        """Hashable key of the options that shape a connection pool (see ``HttpxTransport``).

        Timeouts, size limits, URL encoding and redirect policy are per request and do not
        take part: requests that differ only in them share connections.
        """
        return (
            self.verify_ssl,
            self.use_os_trust_store,
            self.ca_files,
            self.client_certs,
            self.http_version,
            self.use_system_proxy,
            self.respect_env_proxy,
            self.proxy,
        )
