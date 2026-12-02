package main

import (
	"testing"
	"time"

	"github.com/joryirving/containers/testhelpers"
	"github.com/moby/moby/api/types/container"
	"github.com/stretchr/testify/require"
	"github.com/testcontainers/testcontainers-go"
	"github.com/testcontainers/testcontainers-go/wait"
)

func Test(t *testing.T) {
	image := testhelpers.GetTestImage("ghcr.io/joryirving/stackchan:rolling")
	ctx := t.Context()

	// Network is disabled so a startup download cannot mask a missing baked asset.
	c, err := testcontainers.Run(ctx, image,
		testcontainers.WithEnv(map[string]string{
			"OPENCLAW_GATEWAY_TOKEN": "test",
		}),
		testcontainers.WithTmpfs(map[string]string{"/data": "rw,size=64m,mode=0777"}),
		testcontainers.WithConfigModifier(func(config *container.Config) {
			config.User = "65534:65534"
		}),
		testcontainers.WithHostConfigModifier(func(hostConfig *container.HostConfig) {
			hostConfig.NetworkMode = "none"
		}),
		testcontainers.WithWaitStrategy(
			wait.ForExec([]string{
				"python", "-c",
				"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).read()",
			}).WithStartupTimeout(180*time.Second).WithPollInterval(2*time.Second),
		),
	)
	testcontainers.CleanupContainer(t, c)
	require.NoError(t, err)

	testhelpers.TestExecSucceeds(t, c, "python", "-c",
		"import os; assert os.access('/data', os.W_OK); open('/data/probe', 'w').write('ok')")
	testhelpers.TestExecSucceeds(t, c, "python", "-c",
		"import os; assert os.path.isfile('/opt/silero-vad/hubconf.py'); assert os.path.isfile('/opt/silero-vad/src/silero_vad/data/silero_vad.onnx')")
	testhelpers.TestExecSucceeds(t, c, "env", "DB_PATH=/data/probe.db", "RECORDING_DIR=/data/probe_voices",
		"python", "-c", "import server; assert server.aiavatar_app.response_audio_chunk_size == 4096")

	// AIAvatarStackChan expects PCM frames; a WAV container is not playable as PCM.
	testhelpers.TestExecSucceeds(t, c, "python", "-c", `import json
from websockets.sync.client import connect

with connect("ws://127.0.0.1:8000/ws") as ws:
    ws.send(json.dumps({"type": "start", "session_id": "test", "user_id": "miso-stackchan", "channel": "voice"}))
    message = json.loads(ws.recv(timeout=5))
    assert message["type"] == "connected", message
`)
}
