"""TTS response guard keeping failed synthesis from stranding WebSocket clients.

aiavatar's OpenAISpeechSynthesizer returns the raw response body without
checking the HTTP status, WavSampleRatePostprocessor passes non-WAV bytes
through unchanged, and iter_audio_responses parses the payload with wave.open
outside the pipeline's exception handling. A single failed TTS response (an
HTTP error body or a malformed 200) therefore raises wave.Error while the
response is being delivered to the client, skipping the final/error frames the
AIAvatarStackChan firmware needs to clear its serverProcessing_ flag and resume
microphone streaming.

GuardedOpenAISpeechSynthesizer validates the response inside generate(), where
an empty result is a normal no-audio turn: the pipeline delivers a text-only
chunk plus final, so the client always reaches a terminal frame.
"""

import io
import logging
import wave

import httpx
from aiavatar.sts.tts.openai import OpenAISpeechSynthesizer

logger = logging.getLogger(__name__)

_WAVE_SAMPLE_WIDTHS = frozenset({1, 2, 3, 4})


def _validate_wav(audio: bytes) -> str | None:
    """Return a rejection reason for non-PCM-WAV payloads, or None when usable."""
    if not audio:
        return "empty audio payload"
    if len(audio) < 12 or audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        return "payload is not a RIFF/WAVE container"
    try:
        with wave.open(io.BytesIO(audio), "rb") as wav_file:
            channels = wav_file.getnchannels()
            sample_width = wav_file.getsampwidth()
            sample_rate = wav_file.getframerate()
            compression_type = wav_file.getcomptype()
            frames = wav_file.readframes(wav_file.getnframes())
    except (wave.Error, EOFError) as exc:
        return f"invalid WAV data: {exc}"
    if compression_type != "NONE":
        return f"unsupported compressed WAV type: {compression_type}"
    if channels <= 0 or sample_width not in _WAVE_SAMPLE_WIDTHS or sample_rate <= 0:
        return f"invalid WAV format (channels={channels}, sample_width={sample_width}, sample_rate={sample_rate})"
    if not frames or len(frames) % (channels * sample_width) != 0:
        return "WAV contains no complete PCM frames"
    return None


class GuardedOpenAISpeechSynthesizer(OpenAISpeechSynthesizer):
    """OpenAISpeechSynthesizer that fails synthesis instead of returning junk audio."""

    def __init__(self, *, extra_body: dict | None = None, **kwargs):
        super().__init__(**kwargs)
        self.extra_body = extra_body or {}

    def _build_request(self, text: str):
        url, headers, body = super()._build_request(text)
        body.update(self.extra_body)
        if body.get("voice") is None:
            body.pop("voice", None)
        return url, headers, body

    async def read_cache(self, cache_key: str) -> bytes | None:
        cached = await super().read_cache(cache_key)
        if cached and (reason := _validate_wav(cached)):
            logger.warning("TTS cache entry is unusable: bytes=%s, reason=%s", len(cached), reason)
            return None
        return cached

    async def generate(self, text: str, style_info: dict = None, language: str = None) -> bytes:
        url, headers, json_body = self._build_request(text)
        try:
            resp = await self.http_client.post(url=url, headers=headers, json=json_body)
        except httpx.HTTPError as exc:
            logger.warning("TTS request to %s failed: %s", url, exc)
            return b""
        content_type = resp.headers.get("content-type", "")
        if not resp.is_success:
            # Log metadata only: provider bodies are untrusted and may echo request
            # content, so neither bodies nor synthesis text ever reach the logs.
            logger.warning(
                "TTS request failed: status=%s, content_type=%s, bytes=%s",
                resp.status_code, content_type, len(resp.content),
            )
            return b""

        if reason := _validate_wav(resp.content):
            logger.warning(
                "TTS returned unusable audio: status=%s, content_type=%s, bytes=%s, reason=%s",
                resp.status_code, content_type, len(resp.content), reason,
            )
            return b""
        return resp.content
