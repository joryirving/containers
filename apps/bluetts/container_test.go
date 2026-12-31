package main

import (
	"testing"

	"github.com/joryirving/containers/testhelpers"
)

func Test(t *testing.T) {
	// Model load takes a while; give the health wait strategy ample time.
	c := testhelpers.TestHTTPEndpoint(t, testhelpers.GetTestImage("ghcr.io/joryirving/bluetts:rolling"), testhelpers.HTTPTestConfig{
		Port:    "8000",
		Path:    "/health",
		Timeout: 300_000_000_000, // 300s
	}, nil)

	testhelpers.TestExecSucceeds(t, c, "/app/.venv/bin/python", "-c", `
import json
from urllib.request import urlopen

with urlopen("http://127.0.0.1:8000/v1/audio/voices", timeout=10) as response:
    available = {voice["id"] for voice in json.load(response)["data"]}
expected = set("adam ariel daniel david emma ethan jonathan lily maya mia michael noa sara shira tamar yael".split())
if missing := expected - available:
    raise SystemExit(f"Missing voices: {sorted(missing)}")
`)

	// The English frontend loads only on the first synthesis.
	for _, voice := range []string{"mia", "lily"} {
		testhelpers.TestExecSucceeds(t, c, "curl", "-sf",
			"http://127.0.0.1:8000/v1/audio/speech",
			"-H", "Content-Type: application/json",
			"-d", `{"model":"bluev3","input":"ok","voice":"`+voice+`","response_format":"wav"}`,
			"-o", "/tmp/speech.wav")
	}
}

func TestNoGPULoaderPaths(t *testing.T) {
	testhelpers.TestCommandSucceeds(t, testhelpers.GetTestImage("ghcr.io/joryirving/bluetts:rolling"), nil, "/app/.venv/bin/python", "-c", `
import sys
sys.path.insert(0, "/app/src")
import onnxruntime as ort
from blue_onnx import load_onnx
from blue_onnx import webgpu_device
webgpu_device.require_b390 = lambda: None
ort.get_ep_devices = lambda: []
try:
    load_onnx("/app/bluev3_onnx/onnx/duration_predictor_style.onnx", ort.SessionOptions(), ["WebGpuExecutionProvider"])
except (RuntimeError, ModuleNotFoundError) as err:
    assert "webgpu" in str(err).lower(), err
else:
    raise SystemExit("WebGPU unexpectedly succeeded without a GPU")
`)
}
