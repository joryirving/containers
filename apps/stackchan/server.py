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
from runtime_config import CONFIG_FILE_ENV, load_config_file, resolve_settings
from server_config import DEFAULT_OPENAI_BASE_URL, resolve_provider_key
from tts_guard import GuardedOpenAISpeechSynthesizer

CONFIG_FILE = os.environ.get(CONFIG_FILE_ENV)
SETTINGS = resolve_settings(
    os.environ,
    load_config_file(CONFIG_FILE) if CONFIG_FILE else None,
)
SERVER_SETTINGS, VAD_SETTINGS, STT_SETTINGS, LLM_SETTINGS, TTS_SETTINGS, RECORDING_SETTINGS = (
    SETTINGS[name] for name in ("server", "vad", "stt", "llm", "tts", "recording")
)

OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
OPENAI_BASE_URL = LLM_SETTINGS["base_url"] or DEFAULT_OPENAI_BASE_URL

# Speech providers default to the chat backend; a credential is inherited only
# when the endpoint shares its origin, never sent to a different service.
STT_BASE_URL = STT_SETTINGS["base_url"] or OPENAI_BASE_URL
STT_API_KEY = resolve_provider_key(
    OPENAI_API_KEY, os.environ.get("STT_API_KEY"), STT_BASE_URL, OPENAI_BASE_URL, "STT"
)
TTS_BASE_URL = TTS_SETTINGS["base_url"] or OPENAI_BASE_URL
TTS_API_KEY = resolve_provider_key(
    OPENAI_API_KEY, os.environ.get("TTS_API_KEY"), TTS_BASE_URL, OPENAI_BASE_URL, "TTS"
)

# Session routing for OpenClaw gateways; unset keeps a stateless backend.
OPENCLAW_SESSION_KEY = os.environ.get("OPENCLAW_SESSION_KEY")
REQUEST_PREFIX = os.environ.get("REQUEST_PREFIX", "")

WS_API_KEY = os.environ.get("WS_API_KEY")
WS_HOST = SERVER_SETTINGS["host"]
WS_PORT = SERVER_SETTINGS["port"]
DB_PATH = os.environ.get("DB_PATH", "/data/aiavatar.db")
SILERO_HUB_CACHE_PATH = os.environ.get("SILERO_HUB_CACHE_PATH", "/opt/silero-vad")
DEBUG = SERVER_SETTINGS["debug"]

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
    model=STT_SETTINGS["model"],
    language=STT_SETTINGS["language"],
    alternative_languages=STT_SETTINGS["alternative_languages"],
    sample_rate=STT_SETTINGS["sample_rate"],
    min_data_length=STT_SETTINGS["min_data_length"],
    max_connections=STT_SETTINGS["max_connections"],
    max_keepalive_connections=STT_SETTINGS["max_keepalive_connections"],
    timeout=STT_SETTINGS["timeout"],
    debug=DEBUG,
)

vad = SileroStreamSpeechDetector(
    speech_recognizer=stt,
    hub_cache_path=SILERO_HUB_CACHE_PATH,
    debug=DEBUG,
    sample_rate=VAD_SETTINGS["sample_rate"],
    channels=VAD_SETTINGS["channels"],
    chunk_size=VAD_SETTINGS["chunk_size"],
    model_pool_size=VAD_SETTINGS["model_pool_size"],
    preroll_buffer_count=VAD_SETTINGS["preroll_buffer_count"],
    silence_duration_threshold=VAD_SETTINGS["silence_duration_threshold"],
    segment_silence_threshold=VAD_SETTINGS["segment_silence_threshold"],
    max_duration=VAD_SETTINGS["max_duration"],
    min_duration=VAD_SETTINGS["min_duration"],
    min_text_length=VAD_SETTINGS["min_text_length"],
    speech_probability_threshold=VAD_SETTINGS["speech_probability_threshold"],
    volume_db_threshold=VAD_SETTINGS["volume_db_threshold"],
    on_recording_started_min_duration=VAD_SETTINGS["on_recording_started_min_duration"],
    on_recording_started_min_text_length=VAD_SETTINGS["on_recording_started_min_text_length"],
    use_vad_iterator=VAD_SETTINGS["use_vad_iterator"],
)

# Keep ChatGPTService debug disabled independently of DEBUG: AIAvatarKit logs full
# chat_completion_params at INFO when debug=True, including extra_headers and any
# base64 camera images in multimodal messages.
llm = ChatGPTService(
    openai_api_key=OPENAI_API_KEY,
    base_url=OPENAI_BASE_URL,
    model=LLM_SETTINGS["model"],
    db_connection_str=DB_PATH,
    debug=False,
    system_prompt=LLM_SETTINGS["system_prompt"],
    temperature=LLM_SETTINGS["temperature"],
    reasoning_effort=LLM_SETTINGS["reasoning_effort"],
    enable_tool_filtering=LLM_SETTINGS["enable_tool_filtering"],
    extra_body=LLM_SETTINGS["extra_body"],
    initial_messages=LLM_SETTINGS["initial_messages"],
    split_chars=LLM_SETTINGS["split_chars"],
    option_split_chars=LLM_SETTINGS["option_split_chars"],
    option_split_threshold=LLM_SETTINGS["option_split_threshold"],
    split_on_control_tags=LLM_SETTINGS["split_on_control_tags"],
    voice_text_tag=LLM_SETTINGS["voice_text_tag"],
    terminal_voice_text_tag=LLM_SETTINGS["terminal_voice_text_tag"],
    use_dynamic_tools=LLM_SETTINGS["use_dynamic_tools"],
    shared_context_ids=LLM_SETTINGS["shared_context_ids"],
)


@llm.edit_chat_completion_params
def edit_chat_completion_params(chat_completion_params: dict, context_id: str, user_id: str):
    prepare_voice_request(chat_completion_params, OPENCLAW_SESSION_KEY, REQUEST_PREFIX)


tts = GuardedOpenAISpeechSynthesizer(
    openai_api_key=TTS_API_KEY,
    base_url=TTS_BASE_URL,
    model=TTS_SETTINGS["model"],
    speaker=TTS_SETTINGS["speaker"],
    instructions=TTS_SETTINGS["instructions"],
    style_mapper=TTS_SETTINGS["style_mapper"],
    audio_format=TTS_SETTINGS["audio_format"],
    sample_rate=TTS_SETTINGS["sample_rate"],
    max_connections=TTS_SETTINGS["max_connections"],
    max_keepalive_connections=TTS_SETTINGS["max_keepalive_connections"],
    timeout=TTS_SETTINGS["timeout"],
    cache_dir=TTS_SETTINGS["cache_dir"],
    cache_ext=TTS_SETTINGS["cache_ext"],
    debug=DEBUG,
)

aiavatar_app = AIAvatarWebSocketServer(
    channel=SERVER_SETTINGS["channel"],
    api_key=WS_API_KEY,
    db_connection_str=DB_PATH,
    voice_recorder_dir=RECORDING_SETTINGS["voice_dir"],
    voice_recorder_enabled=RECORDING_SETTINGS["voice_enabled"],
    response_audio_chunk_size=SERVER_SETTINGS["response_audio_chunk_size"],
    vad=vad,
    stt=stt,
    llm=llm,
    tts=tts,
    wakewords=SERVER_SETTINGS["wakewords"],
    wakeword_timeout=SERVER_SETTINGS["wakeword_timeout"],
    merge_request_threshold=SERVER_SETTINGS["merge_request_threshold"],
    merge_request_prefix=SERVER_SETTINGS["merge_request_prefix"],
    timestamp_interval_seconds=SERVER_SETTINGS["timestamp_interval_seconds"],
    timestamp_prefix=SERVER_SETTINGS["timestamp_prefix"],
    timestamp_timezone=SERVER_SETTINGS["timestamp_timezone"],
    mute_on_barge_in=SERVER_SETTINGS["mute_on_barge_in"],
    invoke_queue_idle_timeout=SERVER_SETTINGS["invoke_queue_idle_timeout"],
    invoke_timeout=SERVER_SETTINGS["invoke_timeout"],
    use_invoke_queue=SERVER_SETTINGS["use_invoke_queue"],
    send_voiced=SERVER_SETTINGS["send_voiced"],
    insert_channel_tag=SERVER_SETTINGS["insert_channel_tag"],
    debug=DEBUG,
)

app = FastAPI()
app.include_router(aiavatar_app.get_websocket_router(path="/ws"))


@app.get("/healthz")
async def healthz():
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run(app, host=WS_HOST, port=WS_PORT)
