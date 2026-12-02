# stackchan

Voice server image that bridges AIAvatarStackChan-compatible robots and any
OpenAI-compatible speech stack: Silero VAD, an OpenAI-compatible
speech-to-text endpoint, an OpenAI-compatible chat-completions backend, and an
OpenAI-compatible text-to-speech endpoint. PyTorch CPU wheels, AIAvatarKit,
and the pinned Silero VAD checkout are installed at build time, so startup
downloads nothing and the container runs as UID/GID 65534 with a read-only
root filesystem; all writable state belongs on the `/data` volume.

## Endpoints

| Path       | Purpose                                          |
| ---------- | ------------------------------------------------ |
| `GET /healthz` | Liveness/readiness probe                     |
| `WS /ws`       | Audio in, PCM chunks plus text out           |

`/ws` has no authentication by default; set `WS_API_KEY` to require a bearer
token (the stock AIAvatarStackChan firmware cannot send one, so deployments
that use that firmware must protect the endpoint at a gateway). Responses are
chunked into raw PCM frames (`AUDIO_CHUNK_SIZE`) with `pcm_format` metadata
because the firmware plays `audio_data` as PCM and cannot unwrap a WAV
container.

## Configuration

| Variable                 | Required | Default                        | Description                                            |
| ------------------------ | -------- | ------------------------------ | ------------------------------------------------------ |
| `OPENAI_API_KEY`         | yes      | none                           | API key for the chat backend (STT/TTS default to it)   |
| `OPENAI_BASE_URL`        | no       | `https://api.openai.com/v1`    | OpenAI-compatible chat-completions base URL            |
| `OPENAI_MODEL`           | no       | AIAvatarKit default            | Chat model name                                        |
| `STT_API_KEY`            | no       | `OPENAI_API_KEY`               | Speech-to-text API key                                 |
| `STT_BASE_URL`           | no       | `https://api.openai.com/v1`    | Speech-to-text base URL                                |
| `STT_MODEL`              | no       | AIAvatarKit default            | Speech-to-text model                                   |
| `STT_LANGUAGE`           | no       | `en`                           | Spoken language hint                                   |
| `TTS_API_KEY`            | no       | `OPENAI_API_KEY`               | Text-to-speech API key                                 |
| `TTS_BASE_URL`           | no       | `https://api.openai.com/v1`    | Text-to-speech base URL                                |
| `TTS_MODEL`              | no       | AIAvatarKit default            | Text-to-speech model                                   |
| `TTS_VOICE`              | no       | AIAvatarKit default            | Voice name                                             |
| `OPENCLAW_SESSION_KEY`   | no       | unset                          | Route chat through an OpenClaw gateway session; forwards only the latest user turn and sets `x-openclaw-session-key` |
| `REQUEST_PREFIX`         | no       | unset                          | Prefix added to the latest user turn (for example `[channel:voice]`) |
| `WS_API_KEY`             | no       | unset                          | Bearer token required on `/ws`                         |
| `WS_HOST` / `WS_PORT`    | no       | `0.0.0.0` / `8000`             | Listen address                                         |
| `DB_PATH`                | no       | `/data/aiavatar.db`            | SQLite session state; parent must be writable          |
| `RECORDING_DIR`          | no       | `/data/recorded_voices`        | Recorder directory (created even when recording is off) |
| `VOICE_RECORDER_ENABLED` | no       | `false`                        | Store recognized user audio under `RECORDING_DIR`      |
| `SILERO_HUB_CACHE_PATH`  | no       | `/opt/silero-vad`              | Baked Silero VAD checkout loaded offline               |
| `AUDIO_CHUNK_SIZE`       | no       | `4096`                         | PCM bytes per response frame; multiple of frame size   |

## Build and test

```sh
docker buildx bake -f docker-bake.hcl image-local
go test ./apps/stackchan   # requires a running Docker daemon
python -m unittest discover -s apps/stackchan -p 'test_*.py'
```
