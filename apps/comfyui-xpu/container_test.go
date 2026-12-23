package main

import (
	"os"
	"os/exec"
	"strings"
	"testing"

	"github.com/joryirving/containers/testhelpers"
)

// Everything here runs without a GPU: the image's XPU paths need /dev/dri and
// a Panther Lake device, which CI does not have, so device acceptance is done
// on the target host after deployment (see README). These checks pin the
// packaging contract: the ptl-h wheel set, the manifest constraints, and the
// entrypoint wiring. Importing torch without a device is safe and proven by
// intel/llm-scaler's own build (it runs `python -c "import torch"` in a
// device-less build stage).
func TestMemoryFlagSelection(t *testing.T) {
	entrypoint, err := os.ReadFile("scripts/start-comfyui.sh")
	if err != nil {
		t.Fatal(err)
	}
	script := string(entrypoint)
	start := strings.Index(script, "memory_flags=()")
	if start < 0 {
		t.Fatal("memory flag block not found")
	}
	end := strings.Index(script[start:], "\n\nexec python main.py")
	if end < 0 {
		t.Fatal("memory flag block not found")
	}
	block := script[start : start+end]
	if !strings.Contains(script[start+end:], `"${memory_flags[@]}"`) {
		t.Fatal("entrypoint does not pass memory flags to ComfyUI")
	}
	cases := []struct {
		name, settings, want string
	}{
		{"default", "", "--disable-smart-memory\n--cache-none\n"},
		{"legacy off", "COMFYUI_UNLOAD_WEIGHTS=0", ""},
		{"legacy on", "COMFYUI_UNLOAD_WEIGHTS=1", "--disable-smart-memory\n--cache-none\n"},
		{"smart on", "COMFYUI_DISABLE_SMART_MEMORY=0", "--cache-none\n"},
		{"cache on", "COMFYUI_DISABLE_EXECUTION_CACHE=0", "--disable-smart-memory\n"},
		{"overrides legacy", "COMFYUI_UNLOAD_WEIGHTS=0 COMFYUI_DISABLE_SMART_MEMORY=1", "--disable-smart-memory\n"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			cmd := exec.Command("bash", "-c", "unset COMFYUI_UNLOAD_WEIGHTS COMFYUI_DISABLE_SMART_MEMORY COMFYUI_DISABLE_EXECUTION_CACHE; "+tc.settings+"\n"+block+"\nif ((${#memory_flags[@]})); then printf '%s\\n' \"${memory_flags[@]}\"; fi")
			out, err := cmd.CombinedOutput()
			if err != nil || string(out) != tc.want {
				t.Fatalf("got %q, error %v; want %q", out, err, tc.want)
			}
		})
	}
}

func Test(t *testing.T) {
	if os.Getenv("TEST_IMAGE") == "" {
		t.Skip("TEST_IMAGE is set by the CI image test workflow")
	}
	image := testhelpers.GetTestImage("ghcr.io/joryirving/comfyui-xpu:rolling")
	stack, err := os.ReadFile("scripts/xpu-stack.env")
	if err != nil {
		t.Fatal(err)
	}
	pins := make(map[string]string)
	for _, line := range strings.Split(string(stack), "\n") {
		if strings.HasPrefix(line, "#") {
			continue
		}
		if name, value, ok := strings.Cut(line, "="); ok {
			pins[name] = value
		}
	}

	// Rootless per repo standard: the image user is nobody (65534).
	testhelpers.TestCommandSucceeds(t, image, nil, "/bin/sh", "-c", "test \"$(id -u)\" = 65534 && test \"$(id -g)\" = 65534")

	// The runtime dirs the nobody user must write to are owned by it, and the
	// shipped model-path config is in place.
	testhelpers.TestCommandSucceeds(t, image, nil, "/bin/sh", "-c", "test -d /data/input && test -d /data/output && test -d /data/user && test -d /models/host && test -w /data/output && test -r /llm/configs/comfyui_host_models.yaml")

	// Entrypoint present, executable, and it performs the omix_torch_runtime
	// setvars + Torch LD_LIBRARY_PATH reorder.
	testhelpers.TestCommandSucceeds(t, image, nil, "/bin/sh", "-c", "test -x /llm/entrypoints/start_comfyui.sh && grep -q 'oneapi/setvars.sh' /llm/entrypoints/start_comfyui.sh && grep -q 'site-packages/torch/lib' /llm/entrypoints/start_comfyui.sh")

	// The entrypoint wires the shipped model-path config, the /data
	// directories, and the pinned manager into ComfyUI's CLI.
	testhelpers.TestCommandSucceeds(t, image, nil, "/bin/sh", "-c", "grep -q -- '--extra-model-paths-config /llm/configs/comfyui_host_models.yaml' /llm/entrypoints/start_comfyui.sh && grep -q -- '--input-directory /data/input' /llm/entrypoints/start_comfyui.sh && grep -q -- '--output-directory /data/output' /llm/entrypoints/start_comfyui.sh && grep -q -- '--user-directory /data/user' /llm/entrypoints/start_comfyui.sh && grep -q -- '--enable-manager' /llm/entrypoints/start_comfyui.sh && grep -q -- '--disable-smart-memory' /llm/entrypoints/start_comfyui.sh && grep -q -- '--cache-none' /llm/entrypoints/start_comfyui.sh && grep -q 'COMFYUI_UNLOAD_WEIGHTS' /llm/entrypoints/start_comfyui.sh")

	testhelpers.TestCommandSucceeds(t, image, nil, "/bin/sh", "-c", `grep -q 'OMNI_COMFYUI_RESERVE_VRAM_GB:-4' /llm/entrypoints/start_comfyui.sh && grep -q -- '--enable-dynamic-vram' /llm/entrypoints/start_comfyui.sh && grep -q -- '--allocator-preload-path' /llm/entrypoints/start_comfyui.sh && grep -q 'LD_PRELOAD=' /llm/entrypoints/start_comfyui.sh`)
	testhelpers.TestCommandSucceeds(t, image, nil, "/bin/bash", "-c", `set -eo pipefail; export OMNI_COMFYUI_RESERVE_VRAM_GB=bad; if /llm/entrypoints/start_comfyui.sh > /tmp/reserve-test.log 2>&1; then exit 1; fi; grep -q 'must be a nonnegative number' /tmp/reserve-test.log`)
	testhelpers.TestCommandSucceeds(t, image, nil, "/bin/bash", "-c", `set -eo pipefail; export CLI_ARGS='--enable-dynamic-vram --disable-dynamic-vram'; if /llm/entrypoints/start_comfyui.sh > /tmp/dynamic-test.log 2>&1; then exit 1; fi; grep -q 'choose only one DynamicVRAM' /tmp/dynamic-test.log`)
	// Resolve and inspect the native hook without initializing an XPU device.
	testhelpers.TestCommandSucceeds(t, image, nil, "/bin/bash", "-c", `set -eo pipefail; hook=$(python /llm/ComfyUI/custom_nodes/ComfyUI-OmniXPU/runtime_bootstrap.py --allocator-preload-path); test -r "$hook"; for symbol in xpu_ur_hook_is_interposed xpu_ur_hook_enable xpu_ur_hook_disable xpu_ur_hook_get_stats; do nm -D "$hook" | grep -q " $symbol$"; done`)
	// The checked-out ComfyUI must match the version the image was built for.
	testhelpers.TestCommandSucceeds(t, image, nil, "/bin/sh", "-c", `test "$(cat /llm/manifests/comfyui-version.txt)" = "$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' /llm/ComfyUI/comfyui_version.py)"`)

	// Every image-pinned distribution, read from metadata only (no torch import).
	testhelpers.TestCommandSucceeds(t, image, nil, "/opt/venv/bin/python", "-c", `import importlib.metadata as m
import sys
names = ('torch', 'torchvision', 'torchaudio', 'onednn', 'onednn-devel', 'comfy-kitchen', 'comfy-aimdo',
         'comfy-kitchen-xpu-runtime', 'comfy-aimdo-xpu-runtime')
for name, version in zip(names, sys.argv[1:], strict=True):
    assert m.version(name) == version, (name, m.version(name), version)
assert m.version('omni-xpu-kernel')`, pins["TORCH_VERSION"], pins["TORCHVISION_VERSION"],
		pins["TORCHAUDIO_VERSION"], pins["ONEDNN_VERSION"], pins["ONEDNN_VERSION"],
		pins["COMFY_KITCHEN_VERSION"], pins["COMFY_AIMDO_VERSION"], pins["COMFY_KITCHEN_VERSION"], pins["COMFY_AIMDO_VERSION"])

	// ComfyUI-managed distributions must match ComfyUI's own pins, so a
	// ComfyUI bump does not require editing this test.
	testhelpers.TestCommandSucceeds(t, image, nil, "/opt/venv/bin/python", "-c", `import importlib.metadata as m
def pinned(path):
    out = {}
    for line in open(path):
        line = line.split("#", 1)[0].strip()
        if "==" in line and not line.startswith("-"):
            name, version = line.split("==", 1)
            out[name.strip().lower()] = version.strip()
    return out
req = pinned("/llm/ComfyUI/requirements.txt")
mgr = pinned("/llm/ComfyUI/manager_requirements.txt")
for name in ("comfyui-frontend-package", "comfyui-workflow-templates"):
    assert m.version(name) == req[name], (name, m.version(name), req[name])
assert m.version("comfyui-manager") == mgr["comfyui_manager"], (m.version("comfyui-manager"), mgr["comfyui_manager"])`)

	// Both providers must match the installed Torch build and device target.
	testhelpers.TestCommandSucceeds(t, image, nil, "/opt/venv/bin/python", "-c", "import importlib.metadata as m; v = m.version('omni-xpu-kernel'); assert 'ptl' in v, v")
	testhelpers.TestCommandSucceeds(t, image, nil, "/opt/venv/bin/python", "-c", `import importlib.metadata as m
import json
import sys
for name, revision in zip(('comfy-kitchen', 'comfy-aimdo'), sys.argv[2:], strict=True):
    provider = f'{name}-xpu-runtime'
    dist = m.distribution(provider)
    manifest = json.loads(dist.locate_file(provider.replace('-', '_') + '/provider.json').read_text())
    assert manifest['runtime']['xpu_targets'] == [sys.argv[1]], manifest
    assert manifest['runtime']['torch_version'] == m.version('torch'), manifest
    assert manifest['source']['revision'] == revision, manifest
    assert m.version(name) in manifest['canonical_distribution']['compatible_versions'], manifest
    assert dist.files and not any(p.parts[0] in ('comfy_kitchen', 'comfy_aimdo') for p in dist.files)`,
		pins["XPU_TARGET"], pins["COMFY_KITCHEN_COMMIT"], pins["COMFY_AIMDO_COMMIT"])

	// App installation and later pip commands must preserve the native stack.
	testhelpers.TestCommandSucceeds(t, image, nil, "/opt/venv/bin/python", "-c", `import importlib.metadata as m
import os
from pathlib import Path
import re
def constraints(path):
    return dict(line.split('==', 1) for line in Path(path).read_text().splitlines())
runtime = constraints(os.environ['PIP_CONSTRAINT'])
native = constraints('/llm/manifests/xpu-python-constraints.txt')
for name, version in native.items():
    assert runtime.get(name) == version, (name, version)
normalized = {re.sub(r'[-_.]+', '-', name).lower() for name in runtime}
assert {'torch', 'torchvision', 'torchaudio', 'onednn', 'onednn-devel', 'intel-sycl-rt',
        'intel-opencl-rt', 'dpcpp-cpp-rt', 'umf', 'omni-xpu-kernel', 'comfy-kitchen', 'comfy-aimdo',
        'comfy-kitchen-xpu-runtime', 'comfy-aimdo-xpu-runtime'} <= normalized, normalized
for name, version in runtime.items():
    assert m.version(name) == version, (name, version, m.version(name))`)
	testhelpers.TestCommandSucceeds(t, image, nil, "/opt/venv/bin/python", "-m", "pip", "check")
	testhelpers.TestCommandSucceeds(t, image, nil, "/opt/venv/bin/python", "-c", "import torch, torchvision, torchaudio; assert torch.version.xpu")

	testhelpers.TestCommandSucceeds(t, image, nil, "/bin/sh", "-c", "grep -q '^comfyui_frontend_package==' /llm/manifests/comfyui-python-freeze.txt && test -f /llm/manifests/xpu-runtime-providers.sha256 && test ! -d /wheels")

	// App installation must not replace the patched oneDNN library.
	testhelpers.TestCommandSucceeds(t, image, nil, "/opt/venv/bin/python", "-c", `from hashlib import file_digest
from pathlib import Path
import sys
manifest = dict(line.split('=', 1) for line in Path('/llm/manifests/onednn-runtime.env').read_text().splitlines())
library = Path('/opt/venv/lib/libdnnl.so.3').resolve(strict=True)
assert library == Path('/opt/venv/lib', sys.argv[1]) == Path(manifest['library_path']), manifest
assert manifest['patch_sha256'] == sys.argv[2], manifest
with library.open('rb') as f:
    assert file_digest(f, 'sha256').hexdigest() == manifest['library_sha256'], manifest`,
		pins["ONEDNN_LIBRARY"], pins["ONEDNN_PATCH_SHA256"])

	// Custom nodes shipped: the Omni adapter and every pinned third-party
	// node directory.
	testhelpers.TestCommandSucceeds(t, image, nil, "/bin/sh", "-c", "test -d /llm/ComfyUI/custom_nodes/ComfyUI-OmniXPU")
	testhelpers.TestCommandSucceeds(t, image, nil, "/bin/sh", "-c", "for d in ComfyUI-GGUF-XPU ComfyUI-KJNodes comfyui-videohelpersuite comfyui_controlnet_aux ComfyUI_essentials; do test -d \"/llm/ComfyUI/custom_nodes/$d\" || exit 1; done")

	// The launcher can prepare the runtime without a GPU.
	testhelpers.TestCommandSucceeds(t, image, nil, "/llm/entrypoints/start_comfyui.sh", "--help")
}
