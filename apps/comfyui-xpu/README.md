# ComfyUI XPU

This image supports Intel Panther Lake graphics (`ptl-h`) on Linux amd64. It runs as UID and GID 65534. The launcher uses `/data` for input, output, temporary files, and user data. The model configuration refers to `/models/host`.

## Update the image

Renovate tracks ComfyUI in `docker-bake.hcl` and the unpatched custom nodes in `scripts/nodes.env`. The ComfyUI release supplies the frontend, workflow templates, and manager requirements.

Review `scripts/xpu-stack.env` and the OMIX digest in `Dockerfile` together. Use the matching versions from the chosen Intel `llm-scaler` revision. Keep the source revision and patch checksum with the oneDNN package version. Before you merge a stack update, build the amd64 image. Run a workflow on Panther Lake with that image.

The pinned Omni kernel requires the exact oneDNN package version. For example, this stack requires `onednn==2026.0.0`. Do not update this wheel alone. `onednn==2026.1.2` requires an Intel runtime that the installed PyTorch wheel does not allow.

The build resolves PyTorch and oneDNN before it builds the native extensions. It then resolves the app and custom nodes together under the same XPU constraints. Read `/llm/manifests/xpu-stack.env` for the detailed stack pins that the image previously exposed as labels. The same directory records the installed packages and patched library checksum.

## Test a change

Run these commands from this directory on a Linux amd64 Docker builder:

```sh
docker buildx bake --set image-local.target=torch-runtime --set image-local.tags=comfyui-xpu:runtime-check
docker buildx bake
TEST_IMAGE=comfyui-xpu:$(docker buildx bake --list type=variables,format=json | jq -r '.[] | select(.name == "VERSION") | .value')-xpu go test -v .
```

The first build tests dependency resolution without compiling oneDNN or the XPU extensions. The test suite checks the installed packages and launcher without a GPU. On Panther Lake, run a workflow that uses the Omni XPU nodes and DynamicVRAM.
