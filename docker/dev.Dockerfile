# Dev/gates image: the pinned uv image plus the OpenMP runtime LightGBM's shared library
# links against (libgomp.so.1, Debian package libgomp1). See docs/notes/lightgbm.md.
# git: `git ls-files` for the security gate (CI and Linux hosts; on this Windows host it
# runs natively, docs/notes/container_hardening.md).
# Pinned by tag and index digest (verified with `docker buildx imagetools inspect`,
# docs/notes/container_hardening.md). Runs as the non-root user `dev` (uid 1000).
ARG UV_IMAGE=astral/uv:0.13.8-python3.12-trixie-slim@sha256:ee8a8854267a3bd09ac0364420803fb74a069068b5fb279a2cf1df664f7273db
FROM ${UV_IMAGE}
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 git \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 --shell /bin/bash dev \
    && mkdir -p /opt/venv /home/dev/.cache/uv \
    && chown -R dev:dev /opt/venv /home/dev/.cache
USER dev
# The bind-mounted checkout is owned by the host user; git refuses it otherwise.
RUN git config --global --add safe.directory /work
