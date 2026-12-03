# Dev/gates image: the pinned uv image plus the OpenMP runtime LightGBM's shared library
# links against (libgomp.so.1, Debian package libgomp1). See docs/notes/lightgbm.md.
ARG UV_IMAGE_TAG=0.13.8-python3.12-trixie-slim
FROM astral/uv:${UV_IMAGE_TAG}
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
