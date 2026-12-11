# Hosted Scotty (docs/hosted.md): `scotty host` on Fly.io. Node runs Highland's pricing (the site's engine, locked
# down by Node's permission model); Python comes from uv. Build from the repo root:
#   fly deploy . --config deploy/fly.toml --dockerfile deploy/Dockerfile
# Base images by digest (the tag beside it for people); Dependabot (docker, /deploy) moves both.
FROM node:25-bookworm-slim@sha256:81db02c4b671288a03915da9534dbd54f96d0e7c24d80ccc54f5b36b2e684370
COPY --from=ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af /uv /usr/local/bin/uv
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
