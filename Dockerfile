FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1
ENV PATH="/app/.venv/bin:$PATH"
ENV PORT=5463
ENV HOST=0.0.0.0

WORKDIR /app

RUN pip install uv

COPY pyproject.toml uv.lock ./
COPY ./sage ./sage
COPY ./scripts ./scripts

# Install dependencies strictly from lockfile (production dependencies only)
RUN uv sync --no-dev --no-cache

EXPOSE $PORT

# Run the installed binary directly so `uv run` cannot re-sync dev groups at startup.
CMD ["/app/.venv/bin/uvicorn", "sage.main:app", "--host", "0.0.0.0", "--port", "5463", "--proxy-headers"]
