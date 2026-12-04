import time
from collections.abc import Callable

import httpx
import pytest
from mcp.server.auth.provider import AccessToken

from restmcp import JwksTokenVerifier, McpSettings, ThrottledJwksClient, TokenExchanger
from tests.conftest import RESOURCE_URL, Jwks, Upstream

Mint = Callable[..., str]


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(time, "time", clock)
    return clock


def verifier(settings: McpSettings, resource: str = RESOURCE_URL) -> JwksTokenVerifier:
    return JwksTokenVerifier(ThrottledJwksClient(settings.jwks_url), str(settings.issuer_url), resource)


def exchanger(settings: McpSettings, upstream: Upstream, maxsize: int = 10_000) -> TokenExchanger:
    return TokenExchanger(
        settings.token_url,
        settings.client_id,
        settings.client_secret,
        settings.audience,
        transport=httpx.MockTransport(upstream),
        maxsize=maxsize,
    )


def subject(token: str, expires_at: float) -> AccessToken:
    return AccessToken(token=token, client_id="mcp-client", scopes=[], expires_at=int(expires_at))


async def test_unknown_kids_refetch_the_key_set_once_per_cooldown(settings: McpSettings, mint: Mint) -> None:
    tokens = verifier(settings)
    assert await tokens.verify_token(mint()) is not None
    fetched = Jwks.fetches
    assert [await tokens.verify_token(mint(kid=f"forged-{n}")) for n in range(5)] == [None] * 5
    assert Jwks.fetches == fetched + 1


async def test_audience_ignores_a_trailing_slash(settings: McpSettings, mint: Mint) -> None:
    root = "https://mcp.example.test/"
    assert await verifier(settings, root).verify_token(mint(aud=root.removesuffix("/"))) is not None


@pytest.mark.parametrize(("lifetime", "cached_for"), [(600, 270), (100, 70)], ids=["exchanged", "subject"])
async def test_exchanged_tokens_are_served_until_30s_before_either_expires(
    settings: McpSettings, upstream: Upstream, clock: Clock, lifetime: float, cached_for: float
) -> None:
    exchange = exchanger(settings, upstream).exchange
    caller = subject("t1", clock.now + lifetime)
    assert await exchange(caller) == "upstream-1"
    clock.now += cached_for - 1
    assert await exchange(caller) == "upstream-1"
    clock.now += 2
    assert await exchange(caller) == "upstream-2"


async def test_exchange_cache_is_bounded(settings: McpSettings, upstream: Upstream, clock: Clock) -> None:
    exchange = exchanger(settings, upstream, maxsize=1).exchange
    first, second = subject("t1", clock.now + 600), subject("t2", clock.now + 600)
    assert [await exchange(caller) for caller in (first, second, first)] == [
        "upstream-1",
        "upstream-2",
        "upstream-3",
    ]
