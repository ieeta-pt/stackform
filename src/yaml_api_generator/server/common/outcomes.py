"""The outcome each pipeline error answers with; a subclass precedes its base."""

from yaml_api_generator.runtime.outcomes import Outcome

from .steps import ConflictError, ForbiddenError, NotFoundError, UnauthorizedError

ERROR_OUTCOMES: dict[type[Exception], Outcome] = {
    UnauthorizedError: Outcome(401),
    ForbiddenError: Outcome(403),
    NotFoundError: Outcome(404),
    ConflictError: Outcome(409),
    ValueError: Outcome(422),
}
