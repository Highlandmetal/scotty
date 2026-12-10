# Hosted Scotty (docs/hosted.md): `scotty host` on Fly.io. Node runs Highland's pricing (the site's engine, locked
# down by Node's permission model); Python comes from uv. Build from the repo root:
#   fly deploy . --config deploy/fly.toml --dockerfile deploy/Dockerfile
# shortcut: base images by tag, not digest; pin them by digest before this carries customer traffic for long.
FROM node:22-bookworm-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 scotty
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PORT=8080
WORKDIR /app
COPY pyproject.toml uv.lock LICENSE ./
COPY scotty ./scotty
RUN uv sync --frozen --no-dev
USER scotty
# The OpenCascade reader for pricing, fetched once here (pinned version) rather than on a customer's first price.
RUN /app/.venv/bin/scotty prefetch occt
EXPOSE 8080
CMD ["/app/.venv/bin/scotty", "host"]
