package main

import (
	"path/filepath"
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
	appDir, err := filepath.Abs(".")
	require.NoError(t, err)

	// Networking is disabled so a startup download cannot mask a missing baked
	// asset, and the root filesystem is read-only like the deployment contract.
	c, err := testcontainers.Run(t.Context(), image,
		testcontainers.WithEnv(map[string]string{
			"OPENAI_API_KEY": "test",
		}),
		testcontainers.WithTmpfs(map[string]string{
			"/data": "rw,size=64m,mode=0777",
			"/tmp":  "rw,size=64m,mode=0777",
		}),
		testcontainers.WithHostConfigModifier(func(hostConfig *container.HostConfig) {
			hostConfig.NetworkMode = "none"
			hostConfig.ReadonlyRootfs = true
			hostConfig.Binds = []string{appDir + ":/src:ro"}
		}),
		testcontainers.WithWaitStrategy(
			wait.ForExec([]string{
				"python", "-c",
				"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).read()",
			}).WithStartupTimeout(180*time.Second).WithPollInterval(2*time.Second),
		),
	)
	require.NoError(t, err)
	testcontainers.CleanupContainer(t, c)

	// The request-contract unit tests run in CI against the published image.
	testhelpers.TestExecSucceeds(t, c, "python", "-m", "unittest", "discover", "-s", "/src", "-p", "test_*.py")

	testhelpers.TestExecSucceeds(t, c, "python", "-c", "import os; assert os.getuid() == 65534 and os.getgid() == 65534")
	testhelpers.TestExecSucceeds(t, c, "python", "-c", "import os; assert os.access('/data', os.W_OK); open('/data/probe', 'w').write('ok')")
	testhelpers.TestExecSucceeds(t, c, "python", "-c", "import os; assert os.access('/tmp', os.W_OK); open('/tmp/probe', 'w').write('ok')")
	testhelpers.TestExecSucceeds(t, c, "python", "-c", `try:
    open('/readonly-probe', 'w')
except OSError:
    pass
else:
    raise AssertionError('root filesystem is writable')`)
	testhelpers.TestExecSucceeds(t, c, "python", "-c",
		"import os; assert os.path.isfile('/opt/silero-vad/hubconf.py'); assert os.path.isfile('/opt/silero-vad/src/silero_vad/data/silero_vad.onnx')")
	testhelpers.TestExecSucceeds(t, c, "python", "-c",
		"import server; assert server.aiavatar_app.response_audio_chunk_size == 4096")

	// AIAvatarStackChan expects PCM frames; a WAV container is not playable as PCM.
	testhelpers.TestExecSucceeds(t, c, "python", "-c", `import json
from websockets.sync.client import connect

with connect("ws://127.0.0.1:8000/ws") as ws:
    ws.send(json.dumps({"type": "start", "session_id": "test", "user_id": "test-user", "channel": "voice"}))
    message = json.loads(ws.recv(timeout=5))
    assert message["type"] == "connected", message
`)
}
