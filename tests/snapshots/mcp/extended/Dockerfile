FROM python:3.13-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.9.25 /uv /bin/
RUN apt-get update && apt-get install -y --no-install-recommends git
ENV UV_PYTHON_DOWNLOADS=0 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY . .
RUN uv sync --locked --no-dev --no-editable

FROM python:3.13-slim
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"
USER 65534:65534
EXPOSE 8002
CMD ["trustrisk-mcp"]
