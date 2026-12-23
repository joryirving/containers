#!/usr/bin/env bash
set -euo pipefail

# shellcheck source=apps/comfyui-xpu/scripts/xpu-stack.env
source /llm/manifests/xpu-stack.env

pip install "pip==$PIP_VERSION" "setuptools==$SETUPTOOLS_VERSION" "wheel==$WHEEL_VERSION"
# Resolve Torch and oneDNN together. Separate installs can replace the Intel runtime.
pip install --only-binary=:all: --extra-index-url https://download.pytorch.org/whl/xpu \
    "torch==$TORCH_VERSION" "torchvision==$TORCHVISION_VERSION" "torchaudio==$TORCHAUDIO_VERSION" \
    "onednn==$ONEDNN_VERSION" "onednn-devel==$ONEDNN_VERSION" \
    "pytest==$PYTEST_VERSION" "setuptools==$SETUPTOOLS_VERSION" "wheel==$WHEEL_VERSION"
pip check

# Constrain binary packages shared by the native builders and the app.
pip list --format=freeze | LC_ALL=C awk -F '==' '
    { name = tolower($1); gsub(/_/, "-", name) }
    name ~ /^(torch|torchvision|torchaudio|triton-xpu|onednn(-devel)?|dpcpp-cpp-rt|intel-.*|tbb|tcmlib|umf|mkl|onemkl-.*|oneccl(-devel)?|impi-rt|pyzes)$/
' > /llm/manifests/xpu-python-constraints.txt
