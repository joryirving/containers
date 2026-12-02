"""OpenAI-compatible AIAvatarKit voice server for WebSocket clients.

Voice pipeline: Silero VAD -> OpenAI-compatible speech-to-text ->
OpenAI-compatible chat completions -> OpenAI-compatible text-to-speech.

The wire protocol targets the AIAvatarStackChan firmware, which connects to
/ws, streams 16 kHz PCM16 mono, and plays raw PCM. Responses are therefore
chunked into base64 PCM frames with pcm_format metadata instead of a whole
WAV payload.

Every backend defaults to the public OpenAI endpoints and is overridden
through environment variables, so any OpenAI-compatible service works.
Setting OPENCLAW_SESSION_KEY routes the chat backend through an OpenClaw
gateway instead: requests carry the x-openclaw-session-key header and only
the latest user turn is forwarded, because OpenClaw owns the conversation
history.
"""

import logging
import os

import uvicorn
from fastapi import FastAPI
from aiavatar.adapter.websocket.server import AIAvatarWebSocketServer
from aiavatar.sts.vad.stream import SileroStreamSpeechDetector
from aiavatar.sts.stt.openai import OpenAISpeechRecognizer
from aiavatar.sts.llm.chatgpt import ChatGPTService
from request_contract import prepare_voice_request
from server_config import (
    DEFAULT_DEBUG,
    DEFAULT_INVOKE_TIMEOUT,
    DEFAULT_OPENAI_BASE_URL,
    DEFAULT_VAD_SEGMENT_SILENCE_THRESHOLD,
    parse_bool,
    parse_optional_positive_int,
    parse_positive_float,
    resolve_provider_key,
)
from tts_guard import GuardedOpenAISpeechSynthesizer

OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL") or DEFAULT_OPENAI_BASE_URL
OPENAI_MODEL = os.environ.get("OPENAI_MODEL")

# Speech providers default to the chat backend; a credential is inherited only
# when the endpoint shares its origin, never sent to a different service.
STT_BASE_URL = os.environ.get("STT_BASE_URL") or OPENAI_BASE_URL
STT_API_KEY = resolve_provider_key(
    OPENAI_API_KEY, os.environ.get("STT_API_KEY"), STT_BASE_URL, OPENAI_BASE_URL, "STT"
)
STT_MODEL = os.environ.get("STT_MODEL")
STT_LANGUAGE = os.environ.get("STT_LANGUAGE", "en")

TTS_BASE_URL = os.environ.get("TTS_BASE_URL") or OPENAI_BASE_URL
TTS_API_KEY = resolve_provider_key(
    OPENAI_API_KEY, os.environ.get("TTS_API_KEY"), TTS_BASE_URL, OPENAI_BASE_URL, "TTS"
)
TTS_MODEL = os.environ.get("TTS_MODEL")
TTS_VOICE = os.environ.get("TTS_VOICE")
TTS_SAMPLE_RATE = parse_optional_positive_int(
    os.environ.get("TTS_SAMPLE_RATE"), "TTS_SAMPLE_RATE"
)

# Session routing for OpenClaw gateways; unset keeps a stateless backend.
OPENCLAW_SESSION_KEY = os.environ.get("OPENCLAW_SESSION_KEY")
REQUEST_PREFIX = os.environ.get("REQUEST_PREFIX", "")

WS_API_KEY = os.environ.get("WS_API_KEY")
WS_HOST = os.environ.get("WS_HOST", "0.0.0.0")
WS_PORT = int(os.environ.get("WS_PORT", "8000"))
DB_PATH = os.environ.get("DB_PATH", "/data/aiavatar.db")
RECORDING_DIR = os.environ.get("RECORDING_DIR", "/data/recorded_voices")
SILERO_HUB_CACHE_PATH = os.environ.get("SILERO_HUB_CACHE_PATH", "/opt/silero-vad")
AUDIO_CHUNK_SIZE = int(os.environ.get("AUDIO_CHUNK_SIZE", "4096"))
VOICE_RECORDER_ENABLED = os.environ.get("VOICE_RECORDER_ENABLED", "").lower() in ("1", "true", "yes")
INVOKE_TIMEOUT = parse_positive_float(
    os.environ.get("INVOKE_TIMEOUT"), "INVOKE_TIMEOUT", DEFAULT_INVOKE_TIMEOUT
)
VAD_SEGMENT_SILENCE_THRESHOLD = parse_positive_float(
    os.environ.get("VAD_SEGMENT_SILENCE_THRESHOLD"),
    "VAD_SEGMENT_SILENCE_THRESHOLD",
    DEFAULT_VAD_SEGMENT_SILENCE_THRESHOLD,
)
DEBUG = parse_bool(os.environ.get("DEBUG"), "DEBUG", DEFAULT_DEBUG)

# AIAvatarKit emits its debug=True diagnostics (WebSocket PCM metadata, VAD/STT/TTS
# lifecycle, and pipeline transactions, including recognized/synthesized speech text)
# at INFO; keeping the logger at INFO avoids per-frame VAD spam and prevents
# HTTP/WebSocket libraries from logging auth headers or raw audio payloads.
logger = logging.getLogger("aiavatar")
logger.setLevel(logging.INFO)
_handler = logging.StreamHandler()
_handler.setFormatter(logging.Formatter("[%(levelname)s] %(asctime)s : %(message)s"))
logger.addHandler(_handler)

stt = OpenAISpeechRecognizer(
    openai_api_key=STT_API_KEY,
    base_url=STT_BASE_URL,
    model=STT_MODEL or "gpt-transcribe",
    language=STT_LANGUAGE,
    debug=DEBUG,
)

vad = SileroStreamSpeechDetector(
    speech_recognizer=stt,
    segment_silence_threshold=VAD_SEGMENT_SILENCE_THRESHOLD,
    use_vad_iterator=True,
    hub_cache_path=SILERO_HUB_CACHE_PATH,
    debug=DEBUG,
)

# Keep ChatGPTService debug disabled independently of DEBUG: AIAvatarKit logs full
# chat_completion_params at INFO when debug=True, including extra_headers and any
# base64 camera images in multimodal messages.
llm = ChatGPTService(
    openai_api_key=OPENAI_API_KEY,
    base_url=OPENAI_BASE_URL,
    model=OPENAI_MODEL or "gpt-5.6-terra",
    db_connection_str=DB_PATH,
    debug=False,
)


@llm.edit_chat_completion_params
def edit_chat_completion_params(chat_completion_params: dict, context_id: str, user_id: str):
    prepare_voice_request(chat_completion_params, OPENCLAW_SESSION_KEY, REQUEST_PREFIX)


tts = GuardedOpenAISpeechSynthesizer(
    openai_api_key=TTS_API_KEY,
    base_url=TTS_BASE_URL,
    model=TTS_MODEL or "tts-1",
    speaker=TTS_VOICE or "sage",
    sample_rate=TTS_SAMPLE_RATE,
    debug=DEBUG,
)

aiavatar_app = AIAvatarWebSocketServer(
    channel="voice",
    api_key=WS_API_KEY,
    db_connection_str=DB_PATH,
    voice_recorder_dir=RECORDING_DIR,
    voice_recorder_enabled=VOICE_RECORDER_ENABLED,
    response_audio_chunk_size=AUDIO_CHUNK_SIZE,
    vad=vad,
    stt=stt,
    llm=llm,
    tts=tts,
    merge_request_threshold=3.0,
    invoke_timeout=INVOKE_TIMEOUT,
    use_invoke_queue=True,
    debug=DEBUG,
)

app = FastAPI()
app.include_router(aiavatar_app.get_websocket_router(path="/ws"))


@app.get("/healthz")
async def healthz():
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run(app, host=WS_HOST, port=WS_PORT)
