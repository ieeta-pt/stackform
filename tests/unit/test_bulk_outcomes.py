"""How a bulk item answers an error its single route would not map."""

import asyncio

import pytest

from yaml_api_generator.runtime.bulk import Envelope, envelope, fan_out
from yaml_api_generator.runtime.outcomes import Outcome

_DELETE = envelope("DeleteBatch", "delete", 5)


async def _fails(_):
    raise RuntimeError("mongodb://db.internal:27017 refused")


async def _missing(_):
    raise LookupError("posts 'a' not found")


def _results(run, outcomes=None):
    return asyncio.run(fan_out(_DELETE(ids=["a"]), run, outcomes or {}))["results"]


def test_unmapped_error_answers_500_without_its_text():
    assert _results(_fails)[0] == {"index": 0, "id": "a", "status": "error", "code": 500, "message": "Internal Server Error"}


def test_mapped_error_answers_its_outcome_detail():
    result = _results(_missing, {LookupError: Outcome(404, lambda _: "Resource not found")})[0]

    assert (result["code"], result["message"]) == (404, "Resource not found")


def test_envelope_without_its_operation_cannot_be_built():
    with pytest.raises(TypeError):
        Envelope()
