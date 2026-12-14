# Requester

Local desktop analogue of Postman (REST/HTTP only) on **Python 3.14 + PySide6**. No cloud, no telemetry.

Project rules: [AGENTS.md](AGENTS.md). Task board and current status: [STATUS.md](STATUS.md).
Specifications live in [docs/](docs/).

## Requirements

- [uv](https://docs.astral.sh/uv/) (Python package and project manager)
- Python 3.14 (regular build with GIL, not free-threaded `3.14t`); uv finds or installs it
- Windows 11 is the primary target

## Install

```bash
uv sync
```

## Run

```bash
uv run requester                               # GUI
uv run requester --workspace ./.dev-workspace  # GUI on a separate workspace for manual checks
uv run requester --version
```

## Tests and checks

```bash
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

## Corporate network

- **PyPI mirror:** set `UV_INDEX_URL` / `UV_DEFAULT_INDEX`, or add `[[tool.uv.index]]` to `pyproject.toml`.
- **Corporate CA (MITM proxy):** set `UV_SYSTEM_CERTS=1` (older uv: `UV_NATIVE_TLS=1` or `--native-tls`) so uv uses the OS certificate store.
- **Proxy:** `HTTPS_PROXY` / `HTTP_PROXY` / `NO_PROXY`.
- **Python download:** `uv python install 3.14` fetches builds from GitHub. If GitHub is blocked, install Python 3.14
  normally (python.org or your company software catalog) and set `UV_PYTHON_DOWNLOADS=never`;
  alternatively use a mirror via `UV_PYTHON_INSTALL_MIRROR`.

## License

Apache-2.0, see [LICENSE](LICENSE).
