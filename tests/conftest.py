"""Shared pytest configuration and fixtures (docs/TESTING.md sections 3-5)."""

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

# Must be set before any QApplication is created (pytest-qt creates it lazily).
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from tests.support import proxy as proxy_support
from tests.support import server as server_support
from tests.support.fakes import FakeClock, FakeSecretStore, FakeTransport
from tests.support.tls import TlsMaterial, build_tls_material
from tests.support.workspace import make_workspace

TEST_LAYERS = ("unit", "integration", "ui", "e2e")


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add ``--run-network`` (tests marked ``network`` are skipped without it)."""
    parser.addoption(
        "--run-network",
        action="store_true",
        default=False,
        help="run tests marked 'network' (they use the real internet; manual runs only)",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Auto-mark by directory and fixtures; skip ``network`` / ``windows_only`` when needed."""
    skip_network = pytest.mark.skip(reason="needs --run-network")
    skip_not_windows = pytest.mark.skip(reason="Windows only")
    run_network = config.getoption("--run-network")
    tests_dir = Path(__file__).parent
    for item in items:
        try:
            parts = Path(str(item.path)).relative_to(tests_dir).parts
        except ValueError:
            parts = ()
        if len(parts) > 1 and parts[0] in TEST_LAYERS:
            item.add_marker(getattr(pytest.mark, parts[0]))
        if "http2_server" in getattr(item, "fixturenames", ()):
            item.add_marker(pytest.mark.http2)
        if "network" in item.keywords and not run_network:
            item.add_marker(skip_network)
        if "windows_only" in item.keywords and sys.platform != "win32":
            item.add_marker(skip_not_windows)


# ----------------------------------------------------------------------------- servers


@pytest.fixture(scope="session")
def tls_material(tmp_path_factory: pytest.TempPathFactory) -> TlsMaterial:
    """CA, server certificate and client certificate (PEM and PFX) for the whole session."""
    return build_tls_material(tmp_path_factory.mktemp("tls"))


@pytest.fixture(scope="session")
def http_server() -> Iterator[server_support.RunningServer]:
    """HTTP/1.1 test server on a free 127.0.0.1 port."""
    server = server_support.start_http_server()
    yield server
    server.stop()


@pytest.fixture(scope="session")
def slow_server() -> Iterator[server_support.RunningServer]:
    """Separate HTTP server instance for timeout/cancellation tests."""
    server = server_support.start_http_server()
    yield server
    server.stop()


@pytest.fixture(scope="session")
def https_server(tls_material: TlsMaterial) -> Iterator[server_support.RunningServer]:
    """HTTPS server; the certificate is signed by ``.ca_path``."""
    server = server_support.start_http_server(tls_material)
    yield server
    server.stop()


@pytest.fixture(scope="session")
def mtls_server(tls_material: TlsMaterial) -> Iterator[server_support.RunningServer]:
    """HTTPS server that requires a client certificate (``.client_cert_path`` etc.)."""
    server = server_support.start_http_server(tls_material, require_client_cert=True)
    yield server
    server.stop()


@pytest.fixture(scope="session")
def http2_server(tls_material: TlsMaterial) -> Iterator[server_support.RunningServer]:
    """HTTP/2 over TLS (hypercorn, ALPN h2). Tests using it are marked ``http2``."""
    server = server_support.start_http2_server(tls_material)
    yield server
    server.stop()


@pytest.fixture(scope="session")
def proxy_server() -> Iterator[proxy_support.ProxyServer]:
    """HTTP/CONNECT proxy without authentication. Call ``.reset()`` to clear counters."""
    proxy = proxy_support.start_proxy()
    yield proxy
    proxy.stop()


@pytest.fixture(scope="session")
def proxy_server_auth() -> Iterator[proxy_support.ProxyServer]:
    """Proxy that requires Basic auth (``.username`` / ``.password``)."""
    proxy = proxy_support.start_proxy("proxy-user", "proxy-pass")
    yield proxy
    proxy.stop()


# ----------------------------------------------------------------------------- data and fakes


@pytest.fixture
def tmp_workspace(tmp_path: Path) -> Path:
    """Empty workspace folder with the minimal files from DATA_MODEL section 3."""
    return make_workspace(tmp_path / "workspace")


@pytest.fixture
def fake_secrets() -> FakeSecretStore:
    """In-memory secret store."""
    return FakeSecretStore()


@pytest.fixture
def fake_clock() -> FakeClock:
    """Controllable clock."""
    return FakeClock()


@pytest.fixture
def fake_transport() -> FakeTransport:
    """HTTP transport without network (duck-typed until T-013 defines the protocol)."""
    return FakeTransport()


@pytest.fixture
def sample_workspace() -> Path:
    """Workspace built from ``fixtures/postman`` after import."""
    pytest.skip("needs the Postman importer (T-021)")


@pytest.fixture
def script_engine() -> object:
    """``InProcessScriptEngine``."""
    pytest.skip("needs the script engine (T-050)")


@pytest.fixture
def subprocess_script_engine() -> object:
    """Real ScriptHost-backed engine."""
    pytest.skip("needs the script engine (T-050)")


@pytest.fixture
def app_context() -> object:
    """``AppContext`` over ``tmp_workspace`` with isolated settings."""
    pytest.skip("needs AppContext (T-006)")


@pytest.fixture
def main_window(qtbot):  # type: ignore[no-untyped-def]
    """Open main window (currently the empty window from ``requester.main``)."""
    from requester.main import create_main_window

    window = create_main_window()
    qtbot.addWidget(window)
    window.show()
    return window
