#!/usr/bin/env bash
set -eo pipefail

# Keep Torch's SYCL and UR libraries ahead of the compiler's copies.
# shellcheck disable=SC1091
source /opt/intel/oneapi/setvars.sh --force
shopt -s nullglob
torch_library_directories=("${VIRTUAL_ENV}"/lib/python*/site-packages/torch/lib)
shopt -u nullglob
if [[ ${#torch_library_directories[@]} -ne 1 ]]; then
    echo "expected one Torch library directory under ${VIRTUAL_ENV}" >&2
    exit 1
fi
export LD_LIBRARY_PATH="${VIRTUAL_ENV}/lib:${torch_library_directories[0]}:${LD_LIBRARY_PATH:-}"

# shellcheck source=apps/comfyui-xpu/scripts/xpu-stack.env
source /llm/manifests/xpu-stack.env
export TORCH_XPU_ARCH_LIST="$XPU_TARGET" OMNI_XPU_DEVICE="$XPU_TARGET"
cd /llm/ComfyUI

export no_proxy="${no_proxy:-localhost,127.0.0.1}"
reserve_vram_gb="${OMNI_COMFYUI_RESERVE_VRAM_GB:-4}"
if [[ ! "$reserve_vram_gb" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
    echo "OMNI_COMFYUI_RESERVE_VRAM_GB must be a nonnegative number" >&2
    exit 2
fi

read -r -a cli_args <<< "${CLI_ARGS:-}"
dynamic_vram_arguments=(--enable-dynamic-vram)
explicit_dynamic_vram_argument=""
for argument in "${cli_args[@]}" "$@"; do
    case "$argument" in
        --enable-dynamic-vram|--disable-dynamic-vram)
            if [[ -n "$explicit_dynamic_vram_argument" && \
                  "$explicit_dynamic_vram_argument" != "$argument" ]]; then
                echo "choose only one DynamicVRAM enable/disable argument" >&2
                exit 2
            fi
            explicit_dynamic_vram_argument="$argument"
            dynamic_vram_arguments=()
            ;;
    esac
done

if [[ "$explicit_dynamic_vram_argument" == "--disable-dynamic-vram" ]]; then
    if [[ "${AIMDO_XPU_ALLOCATOR_MODE:-}" == "native_hook" ]]; then
        echo "native_hook requires DynamicVRAM" >&2
        exit 2
    fi
else
    native_preload_path=$(python \
        /llm/ComfyUI/custom_nodes/ComfyUI-OmniXPU/runtime_bootstrap.py \
        --allocator-preload-path)
    if [[ -n "$native_preload_path" ]]; then
        export AIMDO_XPU_ALLOCATOR_MODE=native_hook
        export LD_PRELOAD="${native_preload_path}${LD_PRELOAD:+:$LD_PRELOAD}"
    elif [[ "${AIMDO_XPU_ALLOCATOR_MODE:-}" == "native_hook" ]]; then
        echo "native_hook provider returned an empty preload path" >&2
        exit 2
    fi
fi

memory_flags=()
if [[ ${COMFYUI_DISABLE_SMART_MEMORY:-${COMFYUI_UNLOAD_WEIGHTS:-1}} == 1 ]]; then
    memory_flags+=(--disable-smart-memory)
fi
if [[ ${COMFYUI_DISABLE_EXECUTION_CACHE:-${COMFYUI_UNLOAD_WEIGHTS:-1}} == 1 ]]; then
    memory_flags+=(--cache-none)
fi

exec python main.py \
    --listen "${COMFYUI_LISTEN:-0.0.0.0}" \
    --port "${PORT:-8188}" \
    --extra-model-paths-config /llm/configs/comfyui_host_models.yaml \
    --input-directory /data/input \
    --output-directory /data/output \
    --user-directory /data/user \
    --temp-directory /data/temp \
    --enable-manager \
    --reserve-vram "$reserve_vram_gb" \
    "${dynamic_vram_arguments[@]}" \
    "${memory_flags[@]}" \
    "${cli_args[@]}" "$@"
