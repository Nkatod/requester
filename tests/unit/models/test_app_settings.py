"""AppSettings (docs/DATA_MODEL.md section 2.10): Postman defaults, serialization, validation."""

import json
import traceback

import pytest
from pydantic import ValidationError as PydanticValidationError

from requester.core.errors import ValidationError
from requester.core.models import (
    AppSettings,
    ClientCert,
    ProxySettings,
    RequestSettings,
    from_json,
    to_json,
)


def test_general_defaults_match_postman() -> None:
    g = AppSettings().general
    assert g.verify_ssl is True
    assert g.follow_redirects is True
    assert g.request_timeout_ms == 0  # no timeout
    assert g.max_response_size_mb == 50
    assert g.max_display_size_mb == 10
    assert g.send_no_cache_header is True
    assert g.trim_keys_values is False
    assert g.working_directory is None
    assert g.allow_reading_outside_working_dir is True
    assert g.preview_tabs is True
    assert g.autosave_drafts is True
    assert g.script_timeout_ms == 10000


def test_effective_values_for_request_settings_come_from_app_settings() -> None:
    # RequestSettings uses None = "take it from AppSettings"; AppSettings supplies Postman's values.
    rs = RequestSettings()
    g = AppSettings().general
    assert rs.verify_ssl is None
    assert rs.follow_redirects is None
    assert (rs.verify_ssl if rs.verify_ssl is not None else g.verify_ssl) is True
    assert (rs.follow_redirects if rs.follow_redirects is not None else g.follow_redirects) is True
    assert rs.max_redirects == 10
    assert rs.encode_url is True


def test_other_sections_defaults() -> None:
    s = AppSettings()
    assert s.schema_ == "requester.settings/1"
    assert (s.editor.font_family, s.editor.font_size, s.editor.indent_size) == (
        "Cascadia Mono",
        12,
        2,
    )
    assert s.editor.indent_with_tabs is False
    assert s.editor.auto_close_brackets is True
    assert s.editor.word_wrap_response is False
    assert (s.appearance.theme, s.appearance.ui_font_size) == ("dark", 13)
    assert s.appearance.two_pane is False
    assert s.appearance.language == "en"
    p = s.proxy
    assert p.use_system_proxy is True
    assert p.respect_env_vars is True
    assert p.custom_enabled is False
    assert p.custom_types == ["http", "https"]
    assert (p.custom_host, p.custom_port) == ("", 8080)
    assert p.custom_auth_enabled is False
    assert p.custom_username == ""
    assert p.bypass == []
    assert p.pac_url is None
    c = s.certificates
    assert c.use_os_trust_store is True
    assert c.extra_ca_files == []
    assert c.client_certs == []
    h = s.history
    assert (h.enabled, h.max_entries, h.max_age_days) == (True, 5000, 90)
    assert (h.save_response_body, h.max_body_kb) == (True, 256)
    assert s.console.max_entries == 5000
    assert s.ui.geometry is None
    assert s.ui.splitters == {}
    assert s.ui.sidebar_page == "collections"
    assert s.ui.sidebar_collapsed is False
    assert s.recent_workspaces == []
    assert s.last_workspace is None


def test_defaults_are_not_shared_between_instances() -> None:
    a, b = AppSettings(), AppSettings()
    a.proxy.bypass.append("localhost")
    a.proxy.custom_types.append("http")
    a.ui.splitters["main"] = [1, 2]
    a.recent_workspaces.append("w")
    assert b.proxy.bypass == []
    assert b.proxy.custom_types == ["http", "https"]
    assert b.ui.splitters == {}
    assert b.recent_workspaces == []


def test_default_settings_file_contains_only_schema() -> None:
    assert to_json(AppSettings()) == '{\n  "schema": "requester.settings/1"\n}\n'


def full_settings() -> AppSettings:
    s = AppSettings()
    s.general.verify_ssl = False
    s.general.follow_redirects = False
    s.general.request_timeout_ms = 5000
    s.general.working_directory = "C:/work"
    s.editor.font_family = "Consolas"
    s.editor.indent_with_tabs = True
    s.appearance.theme = "system"
    s.appearance.two_pane = True
    s.proxy.custom_enabled = True
    s.proxy.custom_types = ["https"]
    s.proxy.custom_host = "proxy.local"
    s.proxy.custom_username = "bob"
    s.proxy.bypass = ["localhost", "*.corp"]
    s.proxy.pac_url = "http://pac/wpad.dat"
    s.certificates.extra_ca_files = ["ca.pem"]
    s.certificates.client_certs = [
        ClientCert(host="api.example.com", port=8443, crt_path="c.pem", key_path="k.pem"),
        ClientCert(host="*.corp", pfx_path="c.pfx"),
    ]
    s.history.enabled = False
    s.history.max_entries = 10
    s.console.max_entries = 100
    s.ui.geometry = "AAECAw=="
    s.ui.splitters = {"main": [300, 900], "request": [400, 400]}
    s.ui.sidebar_page = "environments"
    s.ui.sidebar_collapsed = True
    s.recent_workspaces = ["a", "b"]
    s.last_workspace = "a"
    return s


def test_roundtrip_full_and_default() -> None:
    for settings in (AppSettings(), full_settings()):
        text = to_json(settings)
        assert text.endswith("\n")
        assert from_json(text, AppSettings) == settings
        assert to_json(from_json(text, AppSettings)) == text


def test_serialization_is_stable_and_omits_defaults() -> None:
    s = AppSettings()
    s.general.verify_ssl = False
    s.proxy.custom_host = "p"
    data = json.loads(to_json(s))
    assert data == {
        "schema": "requester.settings/1",
        "general": {"verify_ssl": False},
        "proxy": {"custom_host": "p"},
    }
    assert list(data) == ["schema", "general", "proxy"]  # field order


def test_schema_key_accepts_both_spellings() -> None:
    assert AppSettings(schema="requester.settings/1") == AppSettings(  # type: ignore[call-arg]
        schema_="requester.settings/1"
    )
    assert json.loads(AppSettings().model_dump_json())["schema"] == "requester.settings/1"


def test_unknown_keys_and_wrong_schema_are_rejected() -> None:
    with pytest.raises(ValidationError):
        from_json('{"schema": "requester.settings/1", "bogus": 1}', AppSettings)
    with pytest.raises(ValidationError):
        from_json('{"schema": "requester.settings/1", "general": {"bogus": 1}}', AppSettings)
    with pytest.raises(ValidationError):
        from_json('{"schema": "requester.settings/2"}', AppSettings)


@pytest.mark.parametrize(
    "payload",
    [
        {"general": {"verify_ssl": "maybe"}},
        {"general": {"request_timeout_ms": -1}},
        {"appearance": {"theme": "pink"}},
        {"proxy": {"custom_port": 70000}},
        {"proxy": {"custom_types": ["socks5"]}},
        {"certificates": {"client_certs": [{"port": 1}]}},  # host is required
        {"history": {"max_entries": -5}},
    ],
)
def test_invalid_values_are_rejected(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        from_json(json.dumps({"schema": "requester.settings/1", **payload}), AppSettings)


def test_invalid_assignment_is_rejected() -> None:
    s = AppSettings()
    with pytest.raises(PydanticValidationError):
        s.appearance.theme = "pink"  # type: ignore[assignment]
    with pytest.raises(PydanticValidationError):
        s.general.verify_ssl = "perhaps"  # type: ignore[assignment]


def test_error_does_not_leak_values() -> None:
    secret = "SECRET-PASSWORD-123"
    with pytest.raises(ValidationError) as info:
        from_json(
            json.dumps({"schema": "requester.settings/1", "proxy": {"custom_port": secret}}),
            AppSettings,
        )
    err = info.value
    assert secret not in str(err) + err.user_message + err.details
    assert secret not in "".join(traceback.format_exception(err))
    assert "proxy.custom_port" in err.details


def test_no_password_fields_exist() -> None:
    # Passwords live in the keyring only (DATA_MODEL.md sections 2.10, 7).
    forbidden = ("password", "passphrase", "secret")
    for model in (ClientCert, ProxySettings):
        assert not [n for n in model.model_fields if any(word in n for word in forbidden)]


def test_from_json_autodetects_settings() -> None:
    from requester.core.models import from_json, to_json

    assert from_json(to_json(AppSettings())) == AppSettings()
