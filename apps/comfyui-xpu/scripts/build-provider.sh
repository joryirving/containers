#!/usr/bin/env bash
set -eo pipefail

# shellcheck source=apps/comfyui-xpu/scripts/xpu-stack.env
source /llm/manifests/xpu-stack.env

case "$1" in
    kitchen)
        name=comfy_kitchen
        repository=https://github.com/xiangyuT/comfy-kitchen-xpu.git
        revision=$COMFY_KITCHEN_COMMIT
        version=$COMFY_KITCHEN_VERSION
        ;;
    aimdo)
        name=comfy_aimdo
        repository=https://github.com/xiangyuT/comfy-aimdo-xpu.git
        revision=$COMFY_AIMDO_COMMIT
        version=$COMFY_AIMDO_VERSION
        ;;
    *) exit 2 ;;
esac

checkout-pinned-source "$repository" "$revision" /tmp/provider
cd /tmp/provider
if [[ "$1" == aimdo ]]; then
    pip install -c /llm/manifests/xpu-python-constraints.txt "setuptools-scm==$SETUPTOOLS_SCM_VERSION"
    # shellcheck disable=SC1091
    source /opt/intel/oneapi/setvars.sh --force
    test -f "$VIRTUAL_ENV/include/unified-runtime/ur_api.h"
    UR_INCLUDE_DIR="$VIRTUAL_ENV/include/unified-runtime" \
        AIMDO_XPU_BUILD_NATIVE_OWNER_DIAGNOSTIC=0 \
        AIMDO_TORCH_PYTHON="$VIRTUAL_ENV/bin/python" ./scripts/build-linux-xpu.sh
    export SETUPTOOLS_SCM_PRETEND_VERSION="$version"
fi

pip wheel . --wheel-dir /tmp/source-wheels --no-deps --no-build-isolation
shopt -s nullglob
wheels=(/tmp/source-wheels/"${name}-${version}-"*.whl)
if [[ ${#wheels[@]} -ne 1 ]]; then
    echo "Expected one $name wheel at version $version." >&2
    exit 1
fi
python packaging/xpu_runtime_provider/build_wheel.py \
    --source-wheel "${wheels[0]}" --output-dir /wheels/provider \
    --source-revision "$revision" --torch-version "$TORCH_VERSION" --xpu-target "$XPU_TARGET"
chmod 0644 /wheels/provider/*.whl
