# stackchan

Voice server image that bridges AIAvatarStackChan-compatible robots and any
OpenAI-compatible speech stack: Silero VAD, an OpenAI-compatible
speech-to-text endpoint, an OpenAI-compatible chat-completions backend, and an
OpenAI-compatible text-to-speech endpoint. PyTorch CPU wheels, AIAvatarKit,
and the pinned Silero VAD checkout are installed at build time, so startup
downloads nothing and the container runs as UID/GID 65534 with a read-only
root filesystem; all writable state belongs on the `/data` volume.

The image is a generic, configurable AIAvatarKit deployment: the supported
upstream settings are exposed through an optional YAML file so tuning does not
require a container release, while credentials stay environment-injected.

## Endpoints

| Path           | Purpose                            |
| -------------- | ---------------------------------- |
| `GET /healthz` | Liveness/readiness probe           |
| `WS /ws`       | Audio in, PCM chunks plus text out |

`/ws` has no authentication by default; set `WS_API_KEY` to require a bearer
token (the stock AIAvatarStackChan firmware cannot send one, so deployments
that use that firmware must protect the endpoint at a gateway). Responses are
chunked into raw PCM frames (`server.response_audio_chunk_size`) with
`pcm_format` metadata because the firmware plays `audio_data` as PCM and
cannot unwrap a WAV container.

## Configuration

Settings resolve in a fixed order per key:

1. **Environment variable** (when the variable is set and non-empty),
2. **YAML configuration file** (when `CONFIG_FILE` points at one),
3. **Built-in default** (identical to previous image releases).

Deployments without a `CONFIG_FILE` behave exactly like the environment-only
releases. Unknown sections or keys, wrong value types, and incompatible
combinations fail at startup before the server binds; errors name the key and
expected type and never echo values, and credentials are never read from YAML,
so the file stays secret-free. See [config.example.yaml](config.example.yaml)
for a fully commented example.

### Environment variables

| Variable                        | Required | Default                     | Description                                                                                                                                                                                                                                                                                                                                                                |
| ------------------------------- | -------- | --------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `OPENAI_API_KEY`                | yes      | none                        | API key for the chat backend                                                                                                                                                                                                                                                                                                                                               |
| `OPENAI_BASE_URL`               | no       | `https://api.openai.com/v1` | OpenAI-compatible chat-completions base URL                                                                                                                                                                                                                                                                                                                                |
| `STT_API_KEY`                   | see desc | inherited                   | Speech-to-text API key; inherited from `OPENAI_API_KEY` only when the STT endpoint shares the chat origin, otherwise required (use a placeholder such as `none` for unauthenticated endpoints)                                                                                                                                                                             |
| `STT_BASE_URL`                  | no       | `OPENAI_BASE_URL`           | Speech-to-text base URL                                                                                                                                                                                                                                                                                                                                                    |
| `TTS_API_KEY`                   | see desc | inherited                   | Text-to-speech API key; same origin rule as `STT_API_KEY`                                                                                                                                                                                                                                                                                                                  |
| `TTS_BASE_URL`                  | no       | `OPENAI_BASE_URL`           | Text-to-speech base URL                                                                                                                                                                                                                                                                                                                                                    |
| `TTS_SAMPLE_RATE`               | no       | unset                       | Target TTS WAV sample rate in Hz; resamples WAV audio before PCM framing when set                                                                                                                                                                                                                                                                                          |
| `OPENCLAW_SESSION_KEY`          | no       | unset                       | Route chat through an OpenClaw gateway session; forwards only the latest user turn and sets `x-openclaw-session-key`                                                                                                                                                                                                                                                       |
| `REQUEST_PREFIX`                | no       | unset                       | Prefix added to the latest user turn (for example `[channel:voice]`)                                                                                                                                                                                                                                                                                                       |
| `WS_API_KEY`                    | no       | unset                       | Bearer token required on `/ws`                                                                                                                                                                                                                                                                                                                                             |
| `WS_HOST` / `WS_PORT`           | no       | `0.0.0.0` / `8000`          | Listen address                                                                                                                                                                                                                                                                                                                                                             |
| `DB_PATH`                       | no       | `/data/aiavatar.db`         | SQLite session state; parent must be writable                                                                                                                                                                                                                                                                                                                              |
| `SILERO_HUB_CACHE_PATH`         | no       | `/opt/silero-vad`           | Baked Silero VAD checkout loaded offline                                                                                                                                                                                                                                                                                                                                   |
| `AUDIO_CHUNK_SIZE`              | no       | `4096`                      | PCM bytes per response frame; positive multiple of the 2-byte mono 16-bit PCM frame                                                                                                                                                                                                                                                                                        |
| `INVOKE_TIMEOUT`                | no       | `60`                        | Maximum seconds per queued speech-to-speech invocation                                                                                                                                                                                                                                                                                                                     |
| `VAD_SEGMENT_SILENCE_THRESHOLD` | no       | `0.05`                      | Seconds of silence before partial segment STT triggers                                                                                                                                                                                                                                                                                                                     |
| `RECORDING_DIR`                 | no       | `/data/recorded_voices`     | Recorder directory (created even when recording is off)                                                                                                                                                                                                                                                                                                                    |
| `VOICE_RECORDER_ENABLED`        | no       | `false`                     | Store recognized user audio under `RECORDING_DIR`                                                                                                                                                                                                                                                                                                                          |
| `DEBUG`                         | no       | `false`                     | Enable AIAvatarKit diagnostic `INFO` logs for STT, VAD, TTS, and WebSocket/pipeline lifecycle (`true`/`false`/`1`/`0`/`yes`/`no`/`on`/`off`). Logs intentionally include recognized and synthesized speech text; `ChatGPTService` debug stays disabled so request headers and multimodal image payloads are not logged, and credentials/raw audio payloads are not emitted |
| `CONFIG_FILE`                   | no       | unset                       | Path to a YAML configuration file (see below)                                                                                                                                                                                                                                                                                                                              |

Failed TTS responses (HTTP errors or non-WAV payloads) are dropped with a
`WARNING` log instead of being forwarded, so a synthesis failure degrades to a
text-only turn and connected clients always receive a terminal `final` frame.
Diagnostics log only response metadata (status, content type, byte count) —
never provider response bodies, credentials, or conversation content.

Wake-word filtering gates microphone speech only: direct device invocations
carrying text or an image (head pats, camera checks) are always processed,
while ambient audio still requires a wake word after
`server.wakeword_timeout`. Audio-bearing invocations count as speech.

### YAML configuration file

Set `CONFIG_FILE` to the path of a YAML file (mount it; the image bakes none).
Every key is optional. Explicit `null` or omitted settings fall through to the next precedence level.

```yaml
server:
    wakewords: [miso]
    wakeword_timeout: 60.0
    invoke_timeout: 180
vad:
    segment_silence_threshold: 0.08
tts:
    sample_rate: 16000
```

### Configuration reference

Defaults below are the container defaults; the "Upstream target" column names
the constructor parameter in the pinned `aiavatar` release.

**`server` → `AIAvatarWebSocketServer`** (host/port bind uvicorn itself)

| Key                          | Default                     | Upstream target                                                                |
| ---------------------------- | --------------------------- | ------------------------------------------------------------------------------ |
| `channel`                    | `voice`                     | `channel`                                                                      |
| `response_audio_chunk_size`  | `4096`                      | `response_audio_chunk_size` (positive multiple of the 2-byte mono PCM16 frame) |
| `send_voiced`                | `false`                     | `send_voiced`                                                                  |
| `mute_on_barge_in`           | `false`                     | `mute_on_barge_in`                                                             |
| `insert_channel_tag`         | `false`                     | `insert_channel_tag` (bool, channel list, or `[channel, tag]` pairs)           |
| `wakewords`                  | unset (always awake)        | `wakewords`                                                                    |
| `wakeword_timeout`           | `60.0`                      | `wakeword_timeout`                                                             |
| `merge_request_threshold`    | `3.0`                       | `merge_request_threshold`                                                      |
| `merge_request_prefix`       | upstream default            | `merge_request_prefix`                                                         |
| `timestamp_interval_seconds` | `0.0` (disabled)            | `timestamp_interval_seconds`                                                   |
| `timestamp_prefix`           | upstream default            | `timestamp_prefix`                                                             |
| `timestamp_timezone`         | `UTC` (validated IANA name) | `timestamp_timezone`                                                           |
| `invoke_timeout`             | `60.0`                      | `invoke_timeout`                                                               |
| `invoke_queue_idle_timeout`  | `10.0`                      | `invoke_queue_idle_timeout`                                                    |
| `use_invoke_queue`           | `true`                      | `use_invoke_queue`                                                             |
| `debug`                      | `false`                     | `debug` (also feeds STT/VAD/TTS components)                                    |
| `host` / `port`              | `0.0.0.0` / `8000`          | uvicorn bind address (not upstream)                                            |

**`vad` → `SileroStreamSpeechDetector`**

| Key                                    | Default | Upstream target                                                   |
| -------------------------------------- | ------- | ----------------------------------------------------------------- |
| `sample_rate`                          | `16000` | `sample_rate` (16000/8000 only, paired with `chunk_size` 512/256) |
| `channels`                             | `1`     | `channels` (mono only: clients stream mono PCM16)                 |
| `chunk_size`                           | `512`   | `chunk_size`                                                      |
| `model_pool_size`                      | `1`     | `model_pool_size`                                                 |
| `preroll_buffer_count`                 | `5`     | `preroll_buffer_count`                                            |
| `silence_duration_threshold`           | `0.5`   | `silence_duration_threshold`                                      |
| `segment_silence_threshold`            | `0.05`  | `segment_silence_threshold`                                       |
| `max_duration`                         | `10.0`  | `max_duration`                                                    |
| `min_duration`                         | `0.2`   | `min_duration`                                                    |
| `min_text_length`                      | `2`     | `min_text_length`                                                 |
| `speech_probability_threshold`         | `0.5`   | `speech_probability_threshold` (0–1 exclusive)                    |
| `volume_db_threshold`                  | unset   | `volume_db_threshold`                                             |
| `on_recording_started_min_duration`    | `1.5`   | `on_recording_started_min_duration`                               |
| `on_recording_started_min_text_length` | `2`     | `on_recording_started_min_text_length`                            |
| `use_vad_iterator`                     | `true`  | `use_vad_iterator`                                                |

**`stt` → `OpenAISpeechRecognizer`**

| Key                         | Default                                                                         | Upstream target             |
| --------------------------- | ------------------------------------------------------------------------------- | --------------------------- |
| `base_url`                  | chat base URL                                                                   | `base_url`                  |
| `model`                     | `gpt-transcribe`                                                                | `model`                     |
| `language`                  | `en`                                                                            | `language`                  |
| `alternative_languages`     | unset                                                                           | `alternative_languages`     |
| `sample_rate`               | `16000` (must equal `vad.sample_rate`; also sets the voice recorder's WAV rate) | `sample_rate`               |
| `min_data_length`           | `4096`                                                                          | `min_data_length`           |
| `timeout`                   | `10.0`                                                                          | `timeout`                   |
| `max_connections`           | `100`                                                                           | `max_connections`           |
| `max_keepalive_connections` | `20`                                                                            | `max_keepalive_connections` |

**`llm` → `ChatGPTService`**

| Key                       | Default                     | Upstream target                                                                                      |
| ------------------------- | --------------------------- | ---------------------------------------------------------------------------------------------------- |
| `base_url`                | `https://api.openai.com/v1` | `base_url`                                                                                           |
| `model`                   | `gpt-5.6-terra`             | `model`                                                                                              |
| `system_prompt`           | unset                       | `system_prompt` (ignored while `OPENCLAW_SESSION_KEY` is set: the OpenClaw session owns the context) |
| `temperature`             | unset                       | `temperature`                                                                                        |
| `reasoning_effort`        | unset                       | `reasoning_effort`                                                                                   |
| `enable_tool_filtering`   | `true`                      | `enable_tool_filtering`                                                                              |
| `extra_body`              | unset                       | `extra_body` (JSON-compatible mapping, ≤4 nesting levels)                                            |
| `initial_messages`        | unset                       | `initial_messages` (`{role, content}` entries; likewise ignored with `OPENCLAW_SESSION_KEY`)         |
| `split_chars`             | unset                       | `split_chars`                                                                                        |
| `option_split_chars`      | unset                       | `option_split_chars`                                                                                 |
| `option_split_threshold`  | `50`                        | `option_split_threshold`                                                                             |
| `split_on_control_tags`   | `true`                      | `split_on_control_tags`                                                                              |
| `voice_text_tag`          | unset                       | `voice_text_tag` (string or list)                                                                    |
| `terminal_voice_text_tag` | unset                       | `terminal_voice_text_tag`                                                                            |
| `use_dynamic_tools`       | `false`                     | `use_dynamic_tools`                                                                                  |
| `shared_context_ids`      | unset                       | `shared_context_ids`                                                                                 |

**`tts` → `GuardedOpenAISpeechSynthesizer`**

| Key                         | Default       | Upstream target                                                                                                          |
| --------------------------- | ------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `base_url`                  | chat base URL | `base_url`                                                                                                               |
| `model`                     | `tts-1`       | `model`                                                                                                                  |
| `speaker`                   | `sage`        | `speaker`                                                                                                                |
| `instructions`              | unset         | `instructions`                                                                                                           |
| `extra_body`                | unset         | Additional request fields. Use `{voice: null, language: English}` to omit the named voice, even when `TTS_VOICE` is set. |
| `style_mapper`              | unset         | `style_mapper` (string→string mapping)                                                                                   |
| `audio_format`              | `wav`         | `audio_format` (`wav` only; other formats cannot be framed as PCM)                                                       |
| `sample_rate`               | unset         | `sample_rate` (WAV resampling before PCM framing)                                                                        |
| `timeout`                   | `10.0`        | `timeout`                                                                                                                |
| `max_connections`           | `100`         | `max_connections`                                                                                                        |
| `max_keepalive_connections` | `20`          | `max_keepalive_connections`                                                                                              |
| `cache_dir`                 | unset         | `cache_dir` (mount a writable path, e.g. under `/data`)                                                                  |
| `cache_ext`                 | `wav`         | `cache_ext`                                                                                                              |

**`recording` → voice recorder wiring**

| Key             | Default                 | Upstream target          |
| --------------- | ----------------------- | ------------------------ |
| `voice_enabled` | `false`                 | `voice_recorder_enabled` |
| `voice_dir`     | `/data/recorded_voices` | `voice_recorder_dir`     |

### Excluded settings and why

Upstream parameters that are deliberately **not** exposed:

- **Credentials** (`openai_api_key` everywhere, `api_key`, `llm_openai_api_key`,
  `openai_client`, `custom_openai_module`): credentials stay environment-injected
  so the YAML file can be mounted world-readable and validation errors cannot leak
  secrets. Key inheritance for split STT/TTS origins keeps using env resolution.
- **Executable/object parameters** (`audio_filters`, `turn_end_gates`,
  `turn_taking_gate`, `context_manager`, `session_state_manager`,
  `performance_recorder`, `voice_recorder`, `db_pool_provider`, `preprocessors`,
  `postprocessors`, `to_linear16`, `custom_openai_module`): these take live Python
  objects; allowing class names in YAML would be arbitrary class loading. The
  defaults are the supported pipeline.
- **`model_path`** (Silero VAD): the image ships a pinned, checksummed Silero
  checkout loaded offline via `SILERO_HUB_CACHE_PATH`; pointing at arbitrary
  model files at runtime is a supply-chain risk.
- **`db_connection_str` / `db_pool_provider`**: `DB_PATH` env stays the single
  knob; it is container path policy rather than a tunable upstream setting.
- **`sts`**: the pipeline is assembled from the components above.
- **`input_sample_rate`, `vad_sample_rate`, `stt_sample_rate`, and the `llm_*` /
  `tts_voicevox_*` quick-start parameters**: only meaningful for the
  upstream default component set, which this image always overrides.
- **Transcription prompt**: `OpenAISpeechRecognizer` in `aiavatar==0.9.2` sends
  only `model` and `language` with the audio; there is no prompt parameter to
  expose. Adding one would require an upstream change.
- **Per-component debug switches**: one `server.debug`/`DEBUG` switch feeds all
  components, keeping `ChatGPTService` always off (it logs full request
  parameters, headers, and image payloads when enabled).

Features that would require **firmware** or **AIAvatarKit** changes (not
configurable here): on-device wake words or barge-in modes beyond
`mute_on_barge_in`, playback buffering/threshold behaviour, streaming STT/TTS
input, transcription prompts, and firmware audio resampling.

## Build and test

```sh
docker buildx bake -f docker-bake.hcl image-local
go test ./apps/stackchan   # requires a running Docker daemon
python -m unittest discover -s apps/stackchan -p 'test_*.py'
```
