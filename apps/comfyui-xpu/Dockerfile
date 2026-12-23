# syntax=docker/dockerfile:1
# Intel Panther Lake (ptl-h), Linux amd64. Native build recipes are adapted
# from intel/llm-scaler, omni/docker/Dockerfile (Apache-2.0).
ARG BASE_IMAGE=intel/omix:0.4.1-devel-ubuntu24.04@sha256:6f8c8893cc89ff441e3604a3d785d78bdbe79726550e88d5cf8eab769444389a
FROM ${BASE_IMAGE} AS toolchain

ARG PYTHON_VERSION=3.12
SHELL ["bash", "-eo", "pipefail", "-c"]

RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt/lists,sharing=locked \
    apt-get update && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends --fix-missing \
        ca-certificates curl ffmpeg git patch \
        python${PYTHON_VERSION}-dev python${PYTHON_VERSION}-venv python3-pip \
        build-essential ninja-build cmake pkg-config \
        libsndfile1 libsm6 libxext6 libgl1 \
        lsb-release numactl wget linux-libc-dev \
        libopengl0 libglx0 libxrender1 libxfixes3 libx11-dev \
        libxi6 libxxf86vm1 libxcursor1 libxrandr2 libxinerama1 \
        libxkbcommon0

ENV VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:/opt/intel/oneapi/compiler/latest/bin:${PATH}" \
    PIP_DISABLE_PIP_VERSION_CHECK=1
ENV LD_LIBRARY_PATH="/opt/venv/lib:/opt/venv/lib/python${PYTHON_VERSION}/site-packages/torch/lib:/opt/intel/oneapi/compiler/latest/lib:/opt/intel/oneapi/dnnl/latest/lib:/opt/intel/oneapi/mkl/latest/lib:/opt/intel/oneapi/tbb/latest/lib:/opt/intel/oneapi/mpi/latest/lib"

COPY scripts/xpu-stack.env /llm/manifests/xpu-stack.env
COPY --chmod=755 scripts/checkout.sh /usr/local/bin/checkout-pinned-source

FROM toolchain AS llm-scaler
RUN source /llm/manifests/xpu-stack.env && \
    checkout-pinned-source https://github.com/intel/llm-scaler.git "$LLM_SCALER_COMMIT" /llm-scaler

FROM toolchain AS torch-runtime
RUN --mount=type=cache,target=/root/.cache/pip \
    --mount=type=bind,source=scripts/install-xpu.sh,target=/tmp/install-xpu.sh \
    python${PYTHON_VERSION} -m venv "$VIRTUAL_ENV" && bash /tmp/install-xpu.sh

FROM torch-runtime AS xpu-base
ARG MAX_JOBS=8
COPY --from=llm-scaler /llm-scaler/omni/patches /llm/patches
RUN --mount=type=bind,source=scripts/build-onednn.sh,target=/tmp/build-onednn.sh \
    MAX_JOBS="$MAX_JOBS" bash /tmp/build-onednn.sh

FROM xpu-base AS kitchen-wheel
RUN --mount=type=cache,target=/root/.cache/pip \
    --mount=type=bind,source=scripts/build-provider.sh,target=/tmp/build-provider.sh \
    bash /tmp/build-provider.sh kitchen

FROM xpu-base AS aimdo-wheel
RUN --mount=type=cache,target=/root/.cache/pip \
    --mount=type=bind,source=scripts/build-provider.sh,target=/tmp/build-provider.sh \
    bash /tmp/build-provider.sh aimdo

FROM xpu-base AS kernel-wheel
COPY --from=llm-scaler /llm-scaler/omni/omni_xpu_kernel /llm/omni_xpu_kernel
RUN --mount=type=cache,target=/root/.cache/pip \
    source /llm/manifests/xpu-stack.env && \
    checkout-pinned-source https://github.com/intel/sycl-tla.git "$SYCL_TLA_COMMIT" /llm/sycl-tla && \
    source /opt/intel/oneapi/setvars.sh --force && \
    TORCH_XPU_ARCH_LIST="$XPU_TARGET" OMNI_XPU_DEVICE="$XPU_TARGET" \
    MAX_JOBS="$MAX_JOBS" CMAKE_BUILD_PARALLEL_LEVEL="$MAX_JOBS" \
    CUTLASS_SYCL_ROOT=/llm/sycl-tla OMNI_XPU_REQUIRE_CUTE=1 \
    pip wheel /llm/omni_xpu_kernel --wheel-dir /wheels --no-deps --no-build-isolation

FROM toolchain AS app-source
COPY --from=llm-scaler /llm-scaler/omni/ComfyUI-OmniXPU /tmp/ComfyUI-OmniXPU
COPY --from=llm-scaler /llm-scaler/omni/patches /llm/patches
ARG VERSION
RUN --mount=type=bind,source=scripts/checkout-app.sh,target=/tmp/checkout-app.sh \
    --mount=type=bind,source=scripts/nodes.env,target=/tmp/nodes.env \
    bash /tmp/checkout-app.sh "$VERSION"

FROM scratch AS xpu-wheels
COPY --from=kernel-wheel /wheels/ /wheels/
COPY --from=kitchen-wheel /wheels/provider/ /wheels/providers/
COPY --from=aimdo-wheel /wheels/provider/ /wheels/providers/

FROM xpu-base AS runtime
ARG BASE_IMAGE
ARG VERSION

COPY --link --from=app-source /llm/ComfyUI /llm/ComfyUI
COPY --from=kernel-wheel /llm/sycl-tla /llm/sycl-tla
COPY --from=llm-scaler /llm-scaler/omni/tools /llm/tools
COPY --from=llm-scaler /llm-scaler/omni/configs/comfyui_host_models.yaml /llm/configs/comfyui_host_models.yaml

# Mount the wheels for installation so the final image never contains their layers.
RUN --mount=type=cache,target=/root/.cache/pip \
    --mount=type=bind,from=xpu-wheels,source=/wheels,target=/wheels \
    --mount=type=bind,source=scripts/install-app.sh,target=/tmp/install-app.sh \
    bash /tmp/install-app.sh "$VERSION" && \
    install -d -o 65534 -g 65534 /data/{input,output,temp,user} /models/host \
        /llm/ComfyUI/{input,output,temp,user,models} && \
    chown -R 65534:65534 /data /models /opt/venv /llm/ComfyUI/custom_nodes

COPY --chmod=755 scripts/start-comfyui.sh /llm/entrypoints/start_comfyui.sh

LABEL org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.base.name="${BASE_IMAGE}" \
      com.intel.omni.image-flavor="comfyui" \
      com.intel.omni.base-image="${BASE_IMAGE}" \
      com.intel.omni.comfyui.version="${VERSION}"

ENV OMNIXPU_INTERPOLATE_FIX=0 \
    OMNIXPU_H3_TE_INT8_CR=1 \
    MAX_JOBS=${MAX_JOBS} \
    CMAKE_BUILD_PARALLEL_LEVEL=${MAX_JOBS} \
    CUTLASS_SYCL_ROOT=/llm/sycl-tla \
    OMNI_XPU_REQUIRE_CUTE=1 \
    UR_INCLUDE_DIR=/opt/venv/include/unified-runtime \
    PIP_EXTRA_INDEX_URL=https://download.pytorch.org/whl/xpu \
    PIP_CONSTRAINT=/llm/manifests/omni-runtime-constraints.txt \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    TMPDIR=/tmp

USER 65534:65534
WORKDIR /llm/ComfyUI
ENTRYPOINT ["/llm/entrypoints/start_comfyui.sh"]
