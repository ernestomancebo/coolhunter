# The shopper API (entrypoints/shopper_main.py) as its own image, for Vercel's
# Container Runtime or a plain `docker run`. Build from the repo root:
#   docker build -f packages/api/shopper.Dockerfile -t coolhunter-shopper .
# shopper.Dockerfile.dockerignore (beside this file) limits the context to what
# the build copies. Settings and secrets come from the environment at run time.

FROM python:3.14-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# The shopper never runs the matcher's models. coolhunter-core imports them
# lazily, so they are left out with every package only they need;
# tests/test_shopper_dockerfile.py recomputes this list from uv.lock.
ARG SKIP="\
 --no-install-package colorama\
 --no-install-package cuda-bindings\
 --no-install-package cuda-pathfinder\
 --no-install-package cuda-toolkit\
 --no-install-package faiss-cpu\
 --no-install-package filelock\
 --no-install-package fsspec\
 --no-install-package ftfy\
 --no-install-package hf-xet\
 --no-install-package huggingface-hub\
 --no-install-package jinja2\
 --no-install-package kernels\
 --no-install-package markdown-it-py\
 --no-install-package mdurl\
 --no-install-package mpmath\
 --no-install-package networkx\
 --no-install-package nvidia-cublas\
 --no-install-package nvidia-cuda-cccl\
 --no-install-package nvidia-cuda-cupti\
 --no-install-package nvidia-cuda-nvrtc\
 --no-install-package nvidia-cuda-runtime\
 --no-install-package nvidia-cudnn-cu13\
 --no-install-package nvidia-cufft\
 --no-install-package nvidia-cufile\
 --no-install-package nvidia-cusolver\
 --no-install-package nvidia-cusparse\
 --no-install-package nvidia-cusparselt-cu13\
 --no-install-package nvidia-ml-py\
 --no-install-package nvidia-nccl-cu13\
 --no-install-package nvidia-nvjitlink\
 --no-install-package nvidia-nvshmem-cu13\
 --no-install-package nvidia-nvtx\
 --no-install-package open-clip-torch\
 --no-install-package polars\
 --no-install-package polars-runtime-32\
 --no-install-package psutil\
 --no-install-package pygments\
 --no-install-package rich\
 --no-install-package safetensors\
 --no-install-package setuptools\
 --no-install-package shellingham\
 --no-install-package sympy\
 --no-install-package timm\
 --no-install-package tokenizers\
 --no-install-package tomlkit\
 --no-install-package torch\
 --no-install-package torchvision\
 --no-install-package tqdm\
 --no-install-package transformers\
 --no-install-package triton\
 --no-install-package typer\
 --no-install-package ultralytics\
 --no-install-package ultralytics-platform\
 --no-install-package ultralytics-thop\
 --no-install-package wcwidth"

# Third-party packages first, so a code change reuses this layer.
COPY pyproject.toml uv.lock ./
COPY packages/api/pyproject.toml packages/api/pyproject.toml
COPY packages/core/pyproject.toml packages/core/pyproject.toml
RUN uv sync --locked --no-dev --package coolhunter-api --no-editable \
    --no-install-workspace $SKIP

COPY packages/api/src packages/api/src
COPY packages/core/src packages/core/src
RUN uv sync --locked --no-dev --package coolhunter-api --no-editable $SKIP

# The shopper has no display, so the headless OpenCV replaces the lock's opencv-python
# at the version the lock chose: no libGL, so no Mesa in the image. Tests and type
# stubs of the installed packages never run, and are left out too.
RUN v="$(uv pip freeze --python /app/.venv/bin/python | sed -n 's/^opencv-python==//p')" \
    && test -n "$v" \
    && uv pip uninstall --python /app/.venv/bin/python opencv-python \
    && uv pip install --python /app/.venv/bin/python --no-deps "opencv-python-headless==$v" \
    && find /app/.venv -type d \( -name tests -o -name test \) -prune -exec rm -rf {} + \
    && find /app/.venv -name '*.pyi' -delete

# The two MediaPipe models and the garment cutout model, checked against their
# pinned sha256.
ENV COOLHUNTER_SELFIE_SEGMENTER_WEIGHTS=/app/weights/mediapipe/selfie_multiclass_256x256.tflite \
    COOLHUNTER_FACE_LANDMARKER_WEIGHTS=/app/weights/mediapipe/face_landmarker.task \
    COOLHUNTER_GARMENT_CUTOUT_WEIGHTS=/app/weights/cutout/u2netp.onnx
RUN /app/.venv/bin/python -m coolhunter_api.entrypoints.fetch_models

FROM python:3.14-slim AS prod
# Shared libraries the wheels link but don't bundle, so importing fails without
# them: GLib for cv2, and the EGL and GLESv2 loaders libmediapipe opens. Nothing
# renders: the face analyser runs on the CPU. libegl1 depends on Mesa (and so on
# LLVM, 150 MB), which only a GPU or software renderer would use, so the loaders
# are installed alone with dpkg.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0t64 \
    && cd /tmp && apt-get download libglvnd0 libegl1 libgles2 \
    && dpkg -i --force-depends ./libglvnd0*.deb ./libegl1*.deb ./libgles2*.deb \
    && rm -rf /tmp/*.deb /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --create-home --home-dir /home/app app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY --from=build /app/weights/mediapipe /app/weights/mediapipe
COPY --from=build /app/weights/cutout /app/weights/cutout
COPY packages/api/migrations /app/migrations
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    COOLHUNTER_MIGRATIONS_DIR=/app/migrations \
    COOLHUNTER_SELFIE_SEGMENTER_WEIGHTS=/app/weights/mediapipe/selfie_multiclass_256x256.tflite \
    COOLHUNTER_FACE_LANDMARKER_WEIGHTS=/app/weights/mediapipe/face_landmarker.task \
    COOLHUNTER_GARMENT_CUTOUT_WEIGHTS=/app/weights/cutout/u2netp.onnx
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT', '8000'), timeout=3)"]
CMD ["sh", "-c", "export COOLHUNTER_BOOT_EPOCH=$(date +%s.%N); if [ \"${COOLHUNTER_MIGRATE_ON_START:-true}\" != \"false\" ]; then python -m coolhunter_api.entrypoints.migrate || exit 1; fi; exec uvicorn coolhunter_api.entrypoints.shopper_main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
