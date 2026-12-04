"""The status each pipeline error answers with; a subclass precedes its base."""

from .steps import ConflictError, ForbiddenError, NotFoundError, UnauthorizedError

ERROR_OUTCOMES: dict[type[Exception], int] = {
    UnauthorizedError: 401,
    ForbiddenError: 403,
    NotFoundError: 404,
    ConflictError: 409,
    ValueError: 422,
}
