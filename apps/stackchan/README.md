# stackchan

Rootless AIAvatarKit voice server image for the StackChan integration in
`joryirving/home-ops`. PyTorch CPU wheels, AIAvatarKit, and the pinned Silero VAD
checkout are installed at image build time, so startup does not download them.

The server listens on port 8000 and serves `/healthz` and `/ws`. It writes SQLite
state under `/data`; audio recording is disabled. The container runs as UID/GID
65534 and expects `/data` to be a writable volume.

Required environment:

| Variable                | Purpose                                             |
| ----------------------- | --------------------------------------------------- |
| `OPENCLAW_GATEWAY_TOKEN` | Bearer token for the OpenClaw gateway               |
| `OPENCLAW_BASE_URL`      | OpenClaw OpenAI-compatible base URL                 |
| `OPENCLAW_SESSION_KEY`   | Persistent OpenClaw voice session key               |
| `STT_BASE_URL`           | OpenAI-compatible Whisper/speaches base URL         |
| `TTS_BASE_URL`           | OpenAI-compatible BlueTTS base URL                  |

`/ws` has no application authentication; put it behind an authenticated
gateway or other trusted network boundary. Responses are sent as raw PCM
frames (`response_audio_chunk_size=4096`) because AIAvatarStackChan does not
unwrap a WAV container from `audio_data`.

Build locally with `docker buildx bake -f docker-bake.hcl image-local`. Run the
contract tests with `python -m unittest test_request_contract.py`.
