#!/usr/bin/env bash
set -eo pipefail

# shellcheck source=apps/comfyui-xpu/scripts/xpu-stack.env
source /llm/manifests/xpu-stack.env
patch_path=/llm/patches/$ONEDNN_PATCH
printf '%s  %s\n' "$ONEDNN_PATCH_SHA256" "$patch_path" | sha256sum --check -
checkout-pinned-source "$ONEDNN_SOURCE_REPOSITORY" "$ONEDNN_SOURCE_COMMIT" /tmp/onednn-source
git -C /tmp/onednn-source apply --check "$patch_path"
git -C /tmp/onednn-source apply "$patch_path"
git -C /tmp/onednn-source diff --check

# shellcheck disable=SC1091
source /opt/intel/oneapi/setvars.sh --force
compiler=/opt/intel/oneapi/compiler/latest/bin
if [[ ! -x "$compiler/icx" || ! -x "$compiler/icpx" ]]; then
    echo 'The pinned OMIX image lacks icx or icpx.' >&2
    exit 1
fi

cmake -S /tmp/onednn-source -B /tmp/onednn-build -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$VIRTUAL_ENV" \
    -DCMAKE_C_COMPILER="$compiler/icx" -DCMAKE_CXX_COMPILER="$compiler/icpx" \
    -DDNNL_BUILD_DOC=OFF -DDNNL_BUILD_EXAMPLES=OFF -DDNNL_BUILD_TESTS=OFF \
    -DDNNL_CPU_RUNTIME=NONE -DDNNL_GPU_RUNTIME=SYCL -DDNNL_GPU_VENDOR=INTEL \
    -DONEDNN_BUILD_GRAPH=OFF
cmake --build /tmp/onednn-build --parallel "$MAX_JOBS"
cmake --install /tmp/onednn-build

library="$VIRTUAL_ENV/lib/$ONEDNN_LIBRARY"
test "$(readlink -f "$VIRTUAL_ENV/lib/libdnnl.so.3")" = "$library"
library_sha256=$(sha256sum "$library" | awk '{print $1}')
printf '%s\n' \
    'schema_version=1' \
    "package_version=$ONEDNN_VERSION" \
    "source_repository=$ONEDNN_SOURCE_REPOSITORY" \
    "source_revision=$ONEDNN_SOURCE_COMMIT" \
    "patch_sha256=$ONEDNN_PATCH_SHA256" \
    "library_path=$library" \
    "library_sha256=$library_sha256" > /llm/manifests/onednn-runtime.env
rm -rf /tmp/onednn-source /tmp/onednn-build
