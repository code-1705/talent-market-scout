FROM python:3.11-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev
COPY web ./web
ENV SCOUT_DATA_DIR=/data PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "uv run --no-dev uvicorn scout.api:app --host 0.0.0.0 --port ${PORT}"]
