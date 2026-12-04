"""Exceptions raised at the REST and OAuth boundaries and translated into tool results by the toolset."""


class RestMcpError(Exception):
    """Base class for every error raised by this package."""


class RestrictedError(RestMcpError):
    """The caller's role may not see this data: the upstream answered 403, or a choice was refused."""


class UpstreamError(RestMcpError):
    """The upstream API answered with an unexpected status or was unreachable."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class ExchangeError(RestMcpError):
    """The caller's token could not be exchanged for an upstream token."""
