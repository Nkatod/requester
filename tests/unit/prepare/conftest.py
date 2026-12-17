"""Fixtures for the ``core.prepare`` tests: a request factory and a synchronous ``prepare``."""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import pytest

from requester.core.models import (
    Auth,
    Body,
    BodyPayload,
    Collection,
    Folder,
    Header,
    PathVariable,
    PreparedRequest,
    QueryParam,
    Request,
    Url,
)
from requester.core.models.app_settings import AppSettings
from requester.core.prepare import (
    AuthApplier,
    AuthApplyContext,
    BodyBuildContext,
    BodyBuilder,
    BuiltBody,
    CookieProvider,
    PrepareResult,
    prepare,
)
from requester.core.variables import VarEntry, VariableContext, VarScope


@dataclass(slots=True)
class FakeBodyBuilder:
    """Records the calls; returns UTF-8 bytes of the resolved raw text."""

    content_type: str | None = "application/json"
    calls: list[Body] = field(default_factory=list)
    contexts: list[BodyBuildContext] = field(default_factory=list)
    size: int | None = None
    warnings: tuple[str, ...] = ()

    def build(self, body: Body, ctx: BodyBuildContext) -> BuiltBody:
        self.calls.append(body)
        self.contexts.append(ctx)
        data = ctx.resolve(body.raw).encode()
        return BuiltBody(
            BodyPayload(kind="bytes", data=data), self.content_type, self.size, self.warnings
        )


class RecordingApplier:
    """Auth applier that records what it got and adds an ``Authorization`` header."""

    def __init__(
        self, header: tuple[str, str] | None = ("Authorization", "Bearer applied")
    ) -> None:
        self.header = header
        self.calls: list[tuple[PreparedRequest, Auth, AuthApplyContext]] = []

    async def apply(self, prepared: PreparedRequest, auth: Auth, ctx: AuthApplyContext) -> None:
        self.calls.append((prepared.model_copy(deep=True), auth, ctx))
        if self.header is not None:
            prepared.headers.append(self.header)
            ctx.add_secret(self.header[1])


@pytest.fixture
def make_request() -> Callable[..., Request]:
    """``make_request(url, headers=[("K", "V")], query=[...], ...)`` -> Request."""

    def make(
        url: str = "https://example.com/",
        *,
        method: str = "GET",
        headers: Sequence[tuple[str, str] | Header] = (),
        query: Sequence[QueryParam] = (),
        path_variables: Sequence[tuple[str, str]] = (),
        auth: Auth | None = None,
        body: Body | None = None,
        **fields: object,
    ) -> Request:
        return Request.model_validate(
            {
                "id": "r1",
                "name": "Req",
                "method": method,
                "url": Url(
                    raw=url,
                    query=list(query),
                    path_variables=[PathVariable(key=k, value=v) for k, v in path_variables],
                ),
                "headers": [
                    h if isinstance(h, Header) else Header(key=h[0], value=h[1]) for h in headers
                ],
                "auth": auth or Auth(type="inherit"),
                "body": body or Body(),
                **fields,
            }
        )

    return make


@pytest.fixture
def make_ctx() -> Callable[..., VariableContext]:
    """``make_ctx({"a": "1"}, secret={"token": "s3cret"})`` -> VariableContext."""

    def make(
        values: dict[str, str] | None = None, *, secret: dict[str, str] | None = None
    ) -> VariableContext:
        ctx = VariableContext()
        entries = [VarEntry(k, v) for k, v in (values or {}).items()]
        entries += [VarEntry(k, v, secret=True) for k, v in (secret or {}).items()]
        ctx.set_entries(VarScope.ENVIRONMENT, entries)
        return ctx

    return make


@pytest.fixture
def run_prepare(make_ctx: Callable[..., VariableContext]) -> Callable[..., PrepareResult]:
    """Synchronous wrapper: ``run_prepare(request, values={...}, secret={...}, chain=[...])``."""

    def run(
        request: Request,
        *,
        chain: Sequence[Collection | Folder] = (),
        values: dict[str, str] | None = None,
        secret: dict[str, str] | None = None,
        ctx: VariableContext | None = None,
        settings: AppSettings | None = None,
        body_builder: BodyBuilder | None = None,
        auth_applier: AuthApplier | None = None,
        cookie_provider: CookieProvider | None = None,
    ) -> PrepareResult:
        return asyncio.run(
            prepare(
                request,
                chain,
                ctx or make_ctx(values, secret=secret),
                settings or AppSettings(),
                body_builder=body_builder,
                auth_applier=auth_applier,
                cookie_provider=cookie_provider,
            )
        )

    return run


@pytest.fixture
def fake_body_builder() -> Callable[..., FakeBodyBuilder]:
    """Factory of :class:`FakeBodyBuilder` (``fake_body_builder(content_type=...)``)."""
    return FakeBodyBuilder


@pytest.fixture
def recording_applier() -> Callable[..., RecordingApplier]:
    """Factory of :class:`RecordingApplier` (``recording_applier(None)`` adds no header)."""
    return RecordingApplier
