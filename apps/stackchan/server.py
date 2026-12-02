"""Minimal AIAvatarKit brain for the M5StackChan desk robot.

Voice pipeline: Silero VAD -> Whisper STT (speaches, Systran/faster-whisper-small.en)
-> OpenClaw gateway chat completions (direct, persistent main session, no
intermediary LLM) -> BlueTTS (bluev3/mia).

The stock StackChan firmware connects to wss://stackchan.jory.dev/ws with
`user_id: miso-stackchan` and `channel: voice`. That user_id is mapped here to
the persistent OpenClaw session key (default `agent:main:miso-stackchan`) via the
`x-openclaw-session-key` header, so the robot talks straight into Miso's main
voice session. OpenClaw owns conversation history; we send only the latest utterance.

Requires the OpenClaw gateway with
`gateway.http.endpoints.chatCompletions.enabled: true` and a token auth mode.
"""

import logging
import os

import uvicorn
from fastapi import FastAPI
from aiavatar.adapter.websocket.server import AIAvatarWebSocketServer
from aiavatar.sts.vad.stream import SileroStreamSpeechDetector
from aiavatar.sts.stt.openai import OpenAISpeechRecognizer
from aiavatar.sts.llm.chatgpt import ChatGPTService
from aiavatar.sts.tts.openai import OpenAISpeechSynthesizer
from request_contract import prepare_voice_request

# === Config (env-driven) ===
OPENCLAW_GATEWAY_TOKEN = os.environ["OPENCLAW_GATEWAY_TOKEN"]
OPENCLAW_BASE_URL = os.environ.get("OPENCLAW_BASE_URL", "http://openclaw.llm:18789/v1")
OPENCLAW_MODEL = os.environ.get("OPENCLAW_MODEL", "openclaw")
# Firmware user_id -> persistent OpenClaw session key.
OPENCLAW_SESSION_KEY = os.environ.get("OPENCLAW_SESSION_KEY", "agent:main:miso-stackchan")

STT_BASE_URL = os.environ.get("STT_BASE_URL", "http://whisper.llm:8080/v1")
STT_MODEL = os.environ.get("STT_MODEL", "Systran/faster-whisper-small.en")
TTS_BASE_URL = os.environ.get("TTS_BASE_URL", "http://bluetts.llm:8000/v1")
TTS_MODEL = os.environ.get("TTS_MODEL", "bluev3")
TTS_VOICE = os.environ.get("TTS_VOICE", "mia")

WS_HOST = os.environ.get("WS_HOST", "0.0.0.0")
WS_PORT = int(os.environ.get("WS_PORT", "8000"))
DB_PATH = os.environ.get("DB_PATH", "/data/aiavatar.db")
RECORDING_DIR = os.environ.get("RECORDING_DIR", "/data/recorded_voices")
SILERO_HUB_CACHE_PATH = os.environ.get("SILERO_HUB_CACHE_PATH", "/opt/silero-vad")
# AIAvatarStackChan expects raw PCM frames, not a WAV container.
AUDIO_CHUNK_SIZE = int(os.environ.get("AUDIO_CHUNK_SIZE", "4096"))

# OpenClaw uses this tag to recognize the utterance came from the robot's
# voice channel (mirrors the upstream AIAvatarKit OpenClaw example).
REQUEST_PREFIX = os.environ.get("REQUEST_PREFIX", "[channel:voice]")

logger = logging.getLogger("aiavatar")
logger.setLevel(logging.INFO)
_handler = logging.StreamHandler()
_handler.setFormatter(logging.Formatter("[%(levelname)s] %(asctime)s : %(message)s"))
logger.addHandler(_handler)

# === STT (VAD + Whisper via OpenAI-compatible speaches) ===
stt = OpenAISpeechRecognizer(
    openai_api_key="none",  # internal Whisper service has no auth
    base_url=STT_BASE_URL,
    model=STT_MODEL,
    language="en",
)

vad = SileroStreamSpeechDetector(
    speech_recognizer=stt,
    segment_silence_threshold=0.05,
    use_vad_iterator=True,
    hub_cache_path=SILERO_HUB_CACHE_PATH,
)

# === LLM (OpenClaw gateway chat completions, direct) ===
llm = ChatGPTService(
    openai_api_key=OPENCLAW_GATEWAY_TOKEN,
    base_url=OPENCLAW_BASE_URL,
    model=OPENCLAW_MODEL,
    db_connection_str=DB_PATH,
)


@llm.edit_chat_completion_params
def edit_chat_completion_params(chat_completion_params: dict, context_id: str, user_id: str):
    prepare_voice_request(chat_completion_params, OPENCLAW_SESSION_KEY, REQUEST_PREFIX)


# === TTS (BlueTTS, OpenAI-compatible) ===
tts = OpenAISpeechSynthesizer(
    openai_api_key="none",  # internal BlueTTS service has no auth
    base_url=TTS_BASE_URL,
    model=TTS_MODEL,
    speaker=TTS_VOICE,
)

# === Pipeline ===
aiavatar_app = AIAvatarWebSocketServer(
    channel="voice",
    db_connection_str=DB_PATH,
    voice_recorder_dir=RECORDING_DIR,
    voice_recorder_enabled=False,
    response_audio_chunk_size=AUDIO_CHUNK_SIZE,
    vad=vad,
    stt=stt,
    llm=llm,
    tts=tts,
    merge_request_threshold=3.0,
    use_invoke_queue=True,  # enables vision/invoke sequence from firmware
)

app = FastAPI()
app.include_router(aiavatar_app.get_websocket_router(path="/ws"))


@app.get("/healthz")
async def healthz():
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run(app, host=WS_HOST, port=WS_PORT)
