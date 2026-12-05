# The simulator, with the tools its entrypoint needs to emulate a Network Profile (ADR 0004).
# Built from the repository root, as the workspace's lock file and contracts are needed.
FROM ghcr.io/astral-sh/uv:0.13.10 AS uv

FROM python:3.12.14-slim-trixie

# iproute2 gives `ip` and `tc`; ping checks the delay a profile adds.
RUN apt-get update \
    && apt-get install -y --no-install-recommends iproute2 iputils-ping \
    && rm -rf /var/lib/apt/lists/*

ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH
WORKDIR /app

# The workspace's members must all be declared for the lock file to be used as it is.
COPY pyproject.toml uv.lock ./
COPY bench/pyproject.toml bench/
COPY backends/custom/pyproject.toml backends/custom/
COPY contracts contracts
COPY simulator simulator
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    uv sync --frozen --no-dev --no-editable --package simulator

COPY scenarios scenarios

# Runs as root to set up netem, then hands over to the owner of runs/ (simulator.netem).
ENTRYPOINT ["python", "-m", "simulator.netem"]
CMD ["--help"]
