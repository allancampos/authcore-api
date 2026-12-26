# Stage 1 installs the dependencies. Only its result is kept, so uv and its cache never reach
# production.
FROM python:3.14-slim-trixie AS builder
RUN pip install --no-cache-dir uv==0.11.32
# Compile to bytecode now: the running container may not write files, and it starts faster.
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# These two files change less often than the code. While they stay the same, Docker reuses this
# layer instead of installing everything again.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-cache

# Stage 2 is the image that runs. Its Python must match stage 1.
FROM python:3.14-slim-trixie
# PYTHONUNBUFFERED sends each log line out at once, so none is lost in a crash.
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY --from=builder /app/.venv .venv
COPY pyproject.toml ./
COPY migrations migrations
COPY app app
# The files belong to root, so an attacker who takes over the API cannot change its code.
# A number, not a name, lets platforms check that this is not root.
USER 10001:10001
EXPOSE 8000
# The list form makes Uvicorn the main process, so it receives the stop signal and can finish
# the requests it is working on.
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
