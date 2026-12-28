# Build only from the repository root, using this Dockerfile's context allowlist.
FROM python:3.12-slim-trixie AS wheels
COPY --from=ghcr.io/astral-sh/uv:0.12.9 /uv /bin/uv
WORKDIR /app/social
ENV UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1
COPY social/pyproject.toml social/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

FROM python:3.12-slim-trixie
RUN apt-get update \
 && apt-get install -y --no-install-recommends libfribidi0 ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --gid 10001 studio \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin studio \
 && install -d -o studio -g studio -m 0700 /state
WORKDIR /app/social
COPY --from=wheels /app/social/.venv ./.venv
ENV PATH="/app/social/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CONTENT_STATE=/state
COPY config/scoring_2026_27.yaml /app/config/scoring_2026_27.yaml
COPY social/editorial.yaml ./
COPY social/comet_social ./comet_social
COPY social/assets ./assets
COPY social/studio ./studio
USER 10001:10001
RUN python -c "from PIL import features; from comet_social import render; assert features.check_feature('raqm')"
CMD ["python", "-m", "comet_social", "serve", "--host", "0.0.0.0", "--port", "8787", "--worker"]
