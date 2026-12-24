# One image for the simulator, the API and the dashboard. Build from the repository root:
#   docker build -f infra/Dockerfile -t sentinel-oms:local .
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.9.28 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
RUN uv sync --frozen --no-default-groups --group ui
# Bake the embedding model in, so the running container needs no network for it.
ENV FASTEMBED_CACHE_PATH=/opt/models
RUN /app/.venv/bin/python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5')"

FROM python:3.12-slim
WORKDIR /app
RUN useradd --uid 10001 --create-home sentinel && install -d -o sentinel /data
COPY --from=build /app/.venv /app/.venv
COPY --from=build /opt/models /opt/models
COPY src ./src
COPY ui ./ui
COPY .streamlit ./.streamlit
COPY knowledge_base ./knowledge_base
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/opt/models \
    HF_HUB_OFFLINE=1 \
    SENTINEL_CHECKPOINTS=/data/checkpoints.sqlite \
    SENTINEL_TRACE_FILE=/data/traces.jsonl \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false \
    STREAMLIT_SERVER_HEADLESS=true
USER 10001:10001
CMD ["uvicorn", "api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8001"]
