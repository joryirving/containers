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
assert result.testsRun >= 49, f"expected at least 49 tests, ran {result.testsRun}"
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
assert server.tts._build_request("Hi")[2]["voice"] == "sage"
from tts_guard import GuardedOpenAISpeechSynthesizer
assert isinstance(server.tts, GuardedOpenAISpeechSynthesizer)
assert server.aiavatar_app.sts.invoke_timeout == 60.0
assert server.vad.segment_silence_threshold == 0.05
import torch
model = server.vad.get_session("smoke-test").vad_iterator.model
with torch.no_grad():
    probability = model(torch.zeros(512), 16000).item()
assert 0.0 <= probability <= 1.0
assert server.aiavatar_app.sts.wakewords is None
assert server.aiavatar_app.sts.insert_channel_tag is False
from pipeline import DeviceEventAwarePipeline
assert isinstance(server.aiavatar_app.sts, DeviceEventAwarePipeline)
assert server.stt.sample_rate == 16000
assert server.aiavatar_app.sts.voice_recorder.sample_rate == server.stt.sample_rate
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
for env_key, setting_key, bad_val in [
    ("TTS_SAMPLE_RATE", "tts.sample_rate", "0"),
    ("INVOKE_TIMEOUT", "server.invoke_timeout", "nan"),
    ("VAD_SEGMENT_SILENCE_THRESHOLD", "vad.segment_silence_threshold", "-0.1"),
    ("AUDIO_CHUNK_SIZE", "server.response_audio_chunk_size", "4097"),
    ("DEBUG", "server.debug", "maybe"),
]:
    env = {**os.environ, "DB_PATH": "/tmp/invalid-check.db", env_key: bad_val}
    proc = subprocess.run(
        [sys.executable, "-c", "import server"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0, f"expected failure for {env_key}={bad_val}"
    assert setting_key in proc.stderr, f"expected {setting_key} in stderr: {proc.stderr}"
`)

	// The YAML configuration surface: a mounted file tunes upstream settings
	// without an image change, and bad files fail startup with named keys only.
	testhelpers.TestExecSucceeds(t, c, "python", "-c", `import os, subprocess, sys
config = """
server:
  wakewords: [miso, stackchan]
  wakeword_timeout: 45.0
  invoke_timeout: 120
  merge_request_threshold: 1.5
  response_audio_chunk_size: 8192
  timestamp_timezone: America/Edmonton
vad:
  segment_silence_threshold: 0.08
  max_duration: 15.0
  channels: 1
stt:
  model: whisper-large
  language: en
  sample_rate: 16000
llm:
  temperature: 0.4
  system_prompt: You are a helpful robot.
tts:
  instructions: Speak warmly.
  extra_body: {voice: null, language: English}
  sample_rate: 16000
  cache_dir: /data/tts-cache
recording:
  voice_enabled: true
  voice_dir: /data/recorded
"""
with open("/tmp/stackchan-config.yaml", "w") as config_file:
    config_file.write(config)

os.environ["DB_PATH"] = "/tmp/yaml-check.db"
os.environ["CONFIG_FILE"] = "/tmp/stackchan-config.yaml"
import server
assert server.aiavatar_app.sts.wakewords == ["miso", "stackchan"]
assert server.aiavatar_app.sts.wakeword_timeout == 45.0
assert server.aiavatar_app.sts.invoke_timeout == 120.0
assert server.aiavatar_app.sts.merge_request_threshold == 1.5
assert server.aiavatar_app.response_audio_chunk_size == 8192
assert server.vad.segment_silence_threshold == 0.08
assert server.vad.max_duration == 15.0
assert server.stt.model == "whisper-large"
assert server.stt.sample_rate == 16000
assert server.llm.temperature == 0.4
assert server.llm.system_prompt == "You are a helpful robot."
assert server.tts.sample_rate == 16000
assert server.tts.cache_dir == "/data/tts-cache"
body = server.tts._build_request("Hi")[2]
assert "voice" not in body and body["language"] == "English"
assert body["instructions"] == "Speak warmly." and body["input"] == "Hi"
assert body["response_format"] == "wav"
assert server.aiavatar_app.sts.voice_recorder_enabled is True
assert server.aiavatar_app.sts.voice_recorder.sample_rate == server.stt.sample_rate
assert str(server.aiavatar_app.sts.voice_recorder.record_dir) == "/data/recorded"

# Explicit env still wins over the YAML file.
proc = subprocess.run(
    [sys.executable, "-c", "import server; assert server.aiavatar_app.sts.invoke_timeout == 180.0"],
    env={**os.environ, "INVOKE_TIMEOUT": "180"},
    capture_output=True, text=True,
)
assert proc.returncode == 0, proc.stderr
`)
	testhelpers.TestExecSucceeds(t, c, "python", "-c", `import os, subprocess, sys
for yaml_body, expected in [
    ("server:\n  not_a_setting: 1", "server.not_a_setting"),
    ("camera:\n  enabled: true", "unknown configuration section 'camera'"),
    ("tts:\n  audio_format: mp3", "tts.audio_format must be 'wav'"),
    ("server:\n  response_audio_chunk_size: 4097", "must be a positive multiple of 2 bytes"),
    ("vad:\n  channels: 2", "vad.channels must be 1"),
    ("llm:\n  temperature: .nan", "must be a finite number"),
    ("server: !!python/object/apply:os.system ['id']", "not valid YAML"),
]:
    path = "/tmp/bad-config.yaml"
    with open(path, "w") as config_file:
        config_file.write(yaml_body)
    env = {**os.environ, "DB_PATH": "/tmp/bad-check.db", "CONFIG_FILE": path}
    proc = subprocess.run(
        [sys.executable, "-c", "import server"],
        env=env, capture_output=True, text=True,
    )
    assert proc.returncode != 0, f"expected failure for: {yaml_body}"
    assert expected in proc.stderr, f"expected {expected!r} in stderr: {proc.stderr}"
    assert "root" not in proc.stderr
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
