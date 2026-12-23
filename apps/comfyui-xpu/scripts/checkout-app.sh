#!/usr/bin/env bash
set -euo pipefail

# shellcheck source=apps/comfyui-xpu/scripts/xpu-stack.env
source /llm/manifests/xpu-stack.env
# shellcheck source=apps/comfyui-xpu/scripts/nodes.env
source /tmp/nodes.env

version=$1
git clone --filter=blob:none --depth 1 --branch "v$version" \
    https://github.com/Comfy-Org/ComfyUI.git /llm/ComfyUI
cd /llm/ComfyUI
test "$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' comfyui_version.py)" = "$version"

cd custom_nodes
checkout-pinned-source https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git "$COMFY_VHS_COMMIT" comfyui-videohelpersuite
checkout-pinned-source https://github.com/kijai/ComfyUI-KJNodes.git "$COMFY_KJNODES_COMMIT" ComfyUI-KJNodes
checkout-pinned-source https://github.com/cubiq/ComfyUI_essentials.git "$COMFY_ESSENTIALS_COMMIT" ComfyUI_essentials
checkout-pinned-source https://github.com/xiangyuT/ComfyUI-GGUF-XPU.git "$COMFY_GGUF_COMMIT" ComfyUI-GGUF-XPU
checkout-pinned-source https://github.com/Fannovel16/comfyui_controlnet_aux.git "$COMFY_CONTROLNET_AUX_COMMIT" comfyui_controlnet_aux

patch_path=/llm/patches/comfyui_controlnet_aux_depth_anything_v2_xpu.patch
git -C comfyui_controlnet_aux apply --check "$patch_path"
git -C comfyui_controlnet_aux apply "$patch_path"
mv /tmp/ComfyUI-OmniXPU ./ComfyUI-OmniXPU
