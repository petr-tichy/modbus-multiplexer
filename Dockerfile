# syntax=docker/dockerfile:1
ARG PYTHON_VERSION=3.13
ARG UV_VERSION=latest

###############################################################################
# uv binary stage
###############################################################################
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

###############################################################################
# Build stage — installs all deps into /app virtual environment
###############################################################################
FROM python:${PYTHON_VERSION}-slim AS build

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app

WORKDIR /workspace

# Step 1: install dependencies only (cached until pyproject.toml / uv.lock change)
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project

# Step 2: install the application itself
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

###############################################################################
# Runtime stage — lean image with only the venv
###############################################################################
FROM python:${PYTHON_VERSION}-slim

# Add dialout group so the process can open serial devices (e.g. /dev/ttyUSB0)
RUN groupadd --system dialout 2>/dev/null || true \
    && useradd --create-home --no-log-init appuser \
    && usermod -aG dialout appuser

COPY --from=build /app /app

ENV PATH="/app/bin:$PATH"

USER appuser

EXPOSE 5020

ENTRYPOINT ["modbus-multiplexer"]
