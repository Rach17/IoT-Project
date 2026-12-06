# The Custom Backend's web service. Built from the repository root, as the workspace's lock file
# and contracts are needed.
FROM ghcr.io/astral-sh/uv:0.13.10 AS uv

FROM python:3.12.14-slim-trixie

ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1
WORKDIR /app

# The workspace's members must all be declared for the lock file to be used as it is.
COPY pyproject.toml uv.lock ./
COPY bench/pyproject.toml bench/
COPY simulator/pyproject.toml simulator/
COPY backends/thingsboard/pyproject.toml backends/thingsboard/
COPY backends/tig/pyproject.toml backends/tig/
COPY contracts contracts
COPY backends/custom backends/custom
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    uv sync --frozen --no-dev --no-editable --package custom-backend

# The starting thresholds, read from /app/config on the first start (`--thresholds` by default).
COPY config/thresholds.yaml config/

RUN useradd --system --no-create-home backend
USER backend
EXPOSE 8000
ENTRYPOINT ["custom-backend", "--host", "0.0.0.0"]
