FROM python:3.13-slim
RUN pip install --no-cache-dir uv==0.12.17
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_NO_CACHE=1 PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

RUN useradd --system app
USER app
ENTRYPOINT ["/app/.venv/bin/python", "-m", "reading_summarizer"]
CMD ["--help"]
