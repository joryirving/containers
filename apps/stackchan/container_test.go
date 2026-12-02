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

	// Run all Python unit tests against the built image, ensuring resampling tests
	// execute with the container's dependencies and are never skipped.
	testhelpers.TestExecSucceeds(t, c, "python", "-c", `import unittest
suite = unittest.defaultTestLoader.discover("/src", pattern="test_*.py")
result = unittest.TextTestRunner(verbosity=2).run(suite)
assert result.wasSuccessful(), "unit tests failed"
assert not result.skipped, f"unexpected skipped tests: {result.skipped}"
assert result.testsRun >= 30, f"expected at least 30 tests, ran {result.testsRun}"
`)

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
	testhelpers.TestExecSucceeds(t, c, "python", "-c", `import logging, os
os.environ["DB_PATH"] = "/tmp/default-check.db"
import server
assert server.aiavatar_app.response_audio_chunk_size == 4096
assert server.tts.sample_rate is None
from tts_guard import GuardedOpenAISpeechSynthesizer
assert isinstance(server.tts, GuardedOpenAISpeechSynthesizer)
assert server.aiavatar_app.sts.invoke_timeout == 60.0
assert server.vad.segment_silence_threshold == 0.05
assert not any([
    server.stt.debug,
    server.vad.debug,
    server.llm.debug,
    server.tts.debug,
    server.aiavatar_app.debug,
    server.aiavatar_app.sts.debug,
])
assert server.logger.level == logging.INFO
`)
	testhelpers.TestExecSucceeds(t, c, "python", "-c", `import asyncio, logging, os, types
os.environ.update({
    "DB_PATH": "/tmp/configured-check.db",
    "OPENCLAW_SESSION_KEY": "agent:sensitive-session",
    "TTS_SAMPLE_RATE": "16000",
    "INVOKE_TIMEOUT": "180",
    "VAD_SEGMENT_SILENCE_THRESHOLD": "0.25",
    "DEBUG": "true",
})
import server
assert server.tts.sample_rate == 16000
assert server.aiavatar_app.sts.invoke_timeout == 180.0
assert server.vad.segment_silence_threshold == 0.25
assert all([
    server.stt.debug,
    server.vad.debug,
    server.tts.debug,
    server.aiavatar_app.debug,
    server.aiavatar_app.sts.debug,
])
assert server.llm.debug is False
assert server.logger.level == logging.INFO

# Exercise the real wired server.llm + edit_chat_completion_params path with DEBUG=true
# to confirm request headers and base64 image payloads are never logged.
captured_logs = []
class _ListHandler(logging.Handler):
    def emit(self, record):
        captured_logs.append(self.format(record))

handler = _ListHandler()
server.logger.addHandler(handler)
captured_params = {}

async def _fake_stream():
    yield types.SimpleNamespace(
        choices=[types.SimpleNamespace(delta=types.SimpleNamespace(content="ok.", tool_calls=None))]
    )

async def _fake_create(**kwargs):
    captured_params.update(kwargs)
    return _fake_stream()

server.llm.openai_client = types.SimpleNamespace(
    chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=_fake_create))
)
image_url = "data:image/jpeg;base64,/9j/SENSITIVE_CAMERA_IMAGE_PAYLOAD=="

async def _run():
    return [
        chunk async for chunk in server.llm.chat_stream(
            context_id="ctx-check",
            user_id="user-check",
            text="describe",
            files=[{"url": image_url}],
        )
    ]

asyncio.run(_run())
assert captured_params["extra_headers"] == {"x-openclaw-session-key": "agent:sensitive-session"}
assert captured_params["messages"][0]["content"][0]["image_url"]["url"] == image_url
joined = "\n".join(captured_logs)
for forbidden in ("Request to ChatGPT", "x-openclaw-session-key", "agent:sensitive-session", "SENSITIVE_CAMERA_IMAGE_PAYLOAD"):
    assert forbidden not in joined, f"unexpected {forbidden!r} in logs: {joined}"
`)
	testhelpers.TestExecSucceeds(t, c, "python", "-c", `import os, subprocess, sys
for key, bad_val in [
    ("TTS_SAMPLE_RATE", "0"),
    ("INVOKE_TIMEOUT", "nan"),
    ("VAD_SEGMENT_SILENCE_THRESHOLD", "-0.1"),
    ("DEBUG", "maybe"),
]:
    env = {**os.environ, "DB_PATH": "/tmp/invalid-check.db", key: bad_val}
    proc = subprocess.run(
        [sys.executable, "-c", "import server"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0, f"expected failure for {key}={bad_val}"
    assert key in proc.stderr, f"expected {key} in stderr: {proc.stderr}"
`)

	// AIAvatarStackChan expects PCM frames; a WAV container is not playable as PCM.
	testhelpers.TestExecSucceeds(t, c, "python", "-c", `import json
from websockets.sync.client import connect

with connect("ws://127.0.0.1:8000/ws") as ws:
    ws.send(json.dumps({"type": "start", "session_id": "test", "user_id": "test-user", "channel": "voice"}))
    message = json.loads(ws.recv(timeout=5))
    assert message["type"] == "connected", message
`)
}
