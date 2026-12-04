"""Run the source route of a bulk route once per item of its envelope."""

from yaml_api_generator.runtime.bulk import BulkItem, DryRunRepository, Envelope, fan_out
from yaml_api_generator.runtime.file_requests import parsed
from yaml_api_generator.runtime.outcomes import Outcomes

from ..pipeline import Pipeline
from ..request_context import RequestContext
from . import Step


def FanOutStep(source: Pipeline, envelope: type[Envelope], record_param: str | None, outcomes: Outcomes) -> Step:
    async def step(ctx: RequestContext) -> RequestContext:
        batch = parsed(envelope, ctx.body)
        ctx.body = None
        repository = DryRunRepository(ctx.repository) if batch.dryRun else ctx.repository

        async def run(item: BulkItem):
            url_params = ctx.url_params if record_param is None else {**ctx.url_params, record_param: item.id}
            done = await source.run(context=ctx, url_params=url_params, body=item.body, repository=repository)
            return done.response

        ctx.response = await fan_out(batch, run, outcomes)
        return ctx

    return step
