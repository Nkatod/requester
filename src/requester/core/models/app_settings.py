"""Application settings, ``settings.json`` (docs/DATA_MODEL.md section 2.10).

Defaults follow Postman: SSL verification on, redirects followed, no request timeout.
Passwords (proxy, client certificates) are never stored here, only in the keyring.
"""

from typing import ClassVar, Literal

from pydantic import Field

from .base import RequesterModel

__all__ = [
    "AppSettings",
    "AppearanceSettings",
    "CertificateSettings",
    "ClientCert",
    "ConsoleSettings",
    "EditorSettings",
    "GeneralSettings",
    "HistorySettings",
    "ProxySettings",
    "ProxyType",
    "Theme",
    "UiState",
]

type Theme = Literal["dark", "light", "system"]
type ProxyType = Literal["http", "https"]


def _default_proxy_types() -> list[ProxyType]:
    return ["http", "https"]


class GeneralSettings(RequesterModel):
    """General behaviour of requests and the workbench."""

    request_timeout_ms: int = Field(default=0, ge=0)  # 0 = no timeout (as in Postman)
    max_response_size_mb: int = Field(default=50, ge=0)  # larger: not loaded (TOO_LARGE)
    max_display_size_mb: int = Field(default=10, ge=0)  # larger: not shown, offer to save
    verify_ssl: bool = True
    follow_redirects: bool = True
    send_no_cache_header: bool = True
    trim_keys_values: bool = False
    working_directory: str | None = None  # base for relative file paths (form-data, binary)
    allow_reading_outside_working_dir: bool = True
    preview_tabs: bool = True
    autosave_drafts: bool = True
    script_timeout_ms: int = Field(default=10000, ge=0)


class EditorSettings(RequesterModel):
    """Code editor look and behaviour."""

    font_family: str = "Cascadia Mono"  # fallbacks: Consolas, monospace
    font_size: int = Field(default=12, ge=1)
    indent_size: int = Field(default=2, ge=1)
    indent_with_tabs: bool = False
    auto_close_brackets: bool = True
    word_wrap_response: bool = False


class AppearanceSettings(RequesterModel):
    """Theme and general UI options."""

    theme: Theme = "dark"
    ui_font_size: int = Field(default=13, ge=1)
    two_pane: bool = False
    language: str = "en"


class ProxySettings(RequesterModel):
    """Proxy configuration; the custom proxy password lives in the keyring."""

    use_system_proxy: bool = True
    respect_env_vars: bool = True  # HTTP_PROXY / HTTPS_PROXY / NO_PROXY
    custom_enabled: bool = False
    custom_types: list[ProxyType] = Field(
        default_factory=lambda: list[ProxyType](("http", "https"))
    )
    custom_host: str = ""
    custom_port: int = Field(default=8080, ge=0, le=65535)
    custom_auth_enabled: bool = False
    custom_username: str = ""
    bypass: list[str] = Field(default_factory=list)
    pac_url: str | None = None  # T-086


class ClientCert(RequesterModel):
    """A client certificate for ``host[:port]``; the passphrase lives in the keyring."""

    host: str
    port: int | None = Field(default=None, ge=0, le=65535)
    crt_path: str | None = None
    key_path: str | None = None
    pfx_path: str | None = None


class CertificateSettings(RequesterModel):
    """CA and client certificates."""

    use_os_trust_store: bool = True
    extra_ca_files: list[str] = Field(default_factory=list)
    client_certs: list[ClientCert] = Field(default_factory=list)


class HistorySettings(RequesterModel):
    """Request history retention."""

    enabled: bool = True
    max_entries: int = Field(default=5000, ge=0)
    max_age_days: int = Field(default=90, ge=0)
    save_response_body: bool = True
    max_body_kb: int = Field(default=256, ge=0)


class ConsoleSettings(RequesterModel):
    """In-app console."""

    max_entries: int = Field(default=5000, ge=0)


class UiState(RequesterModel):
    """Window state, written by the application itself."""

    geometry: str | None = None
    splitters: dict[str, list[int]] = Field(default_factory=dict)
    sidebar_page: str = "collections"
    sidebar_collapsed: bool = False


class AppSettings(RequesterModel):
    """Contents of ``settings.json``."""

    ALWAYS_DUMP: ClassVar[frozenset[str]] = frozenset({"schema_"})

    schema_: Literal["requester.settings/1"] = Field(default="requester.settings/1", alias="schema")
    general: GeneralSettings = Field(default_factory=GeneralSettings)
    editor: EditorSettings = Field(default_factory=EditorSettings)
    appearance: AppearanceSettings = Field(default_factory=AppearanceSettings)
    proxy: ProxySettings = Field(default_factory=ProxySettings)
    certificates: CertificateSettings = Field(default_factory=CertificateSettings)
    history: HistorySettings = Field(default_factory=HistorySettings)
    console: ConsoleSettings = Field(default_factory=ConsoleSettings)
    ui: UiState = Field(default_factory=UiState)
    recent_workspaces: list[str] = Field(default_factory=list)
    last_workspace: str | None = None
