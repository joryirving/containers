#!/usr/bin/env bash
set -euo pipefail

# shellcheck source=apps/comfyui-xpu/scripts/xpu-stack.env
source /llm/manifests/xpu-stack.env

cd /llm/ComfyUI
# These two official packages must match their separately named XPU providers.
sed -E '/^[[:space:]]*comfy[-_](kitchen|aimdo)([[:space:]<>=!~;#]|$)/d' \
    requirements.txt > /tmp/comfyui-requirements.txt
pip install -c /llm/manifests/xpu-python-constraints.txt \
    -r /tmp/comfyui-requirements.txt -r manager_requirements.txt \
    -r custom_nodes/comfyui-videohelpersuite/requirements.txt \
    -r custom_nodes/ComfyUI-KJNodes/requirements.txt \
    -r custom_nodes/ComfyUI_essentials/requirements.txt \
    -r custom_nodes/ComfyUI-GGUF-XPU/requirements.txt \
    -r custom_nodes/comfyui_controlnet_aux/requirements.txt \
    "comfy-kitchen==$COMFY_KITCHEN_VERSION" "comfy-aimdo==$COMFY_AIMDO_VERSION" \
    /wheels/omni_xpu_kernel-*.whl \
    /wheels/providers/comfy_kitchen_xpu_runtime-*.whl \
    /wheels/providers/comfy_aimdo_xpu_runtime-*.whl
pip check
rm /tmp/comfyui-requirements.txt

cd /llm/manifests
printf '%s\n' "$1" > comfyui-version.txt
sha256sum /wheels/providers/*.whl > xpu-runtime-providers.sha256
pip freeze --all | LC_ALL=C sort > comfyui-python-freeze.txt
{
    cat xpu-python-constraints.txt
    pip list --format=freeze | LC_ALL=C awk -F '==' '
        { name = tolower($1); gsub(/_/, "-", name) }
        name ~ /^(omni-xpu-kernel|comfy-kitchen(-xpu-runtime)?|comfy-aimdo(-xpu-runtime)?)$/
    '
} | LC_ALL=C sort > omni-runtime-constraints.txt
