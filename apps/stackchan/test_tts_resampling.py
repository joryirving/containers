import base64
import importlib.util
import io
import logging
import math
import os
import struct
import tempfile
import types
import unittest
import wave

from request_contract import prepare_voice_request

HAS_AIAVATAR = importlib.util.find_spec("aiavatar") is not None
if HAS_AIAVATAR:
    import httpx
    from aiavatar.adapter.models import AIAvatarResponse
    from aiavatar.adapter.websocket.server import iter_audio_responses
    from aiavatar.sts.llm.chatgpt import ChatGPTService
    from aiavatar.sts.stt.openai import OpenAISpeechRecognizer
    from aiavatar.sts.tts.openai import OpenAISpeechSynthesizer


def _make_sine_wav(
    sample_rate: int = 44100,
    channels: int = 1,
    sample_width: int = 2,
    duration_sec: float = 0.5,
    frequency_hz: float = 440.0,
) -> bytes:
    """Build an uncompressed PCM WAV fixture matching 44.1 kHz 16-bit mono TTS output."""
    frame_count = int(sample_rate * duration_sec)
    samples = [
        int(16000 * math.sin(2.0 * math.pi * frequency_hz * idx / sample_rate))
        for idx in range(frame_count)
    ]
    pcm = struct.pack(f"<{len(samples)}h", *samples)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()


@unittest.skipUnless(HAS_AIAVATAR, "aiavatar runtime dependencies not installed")
class TtsResamplingAndDebugLoggingTests(unittest.IsolatedAsyncioTestCase):
    async def test_unset_sample_rate_preserves_44100hz_wav_fixture(self):
        source_wav = _make_sine_wav(sample_rate=44100, duration_sec=0.5)
        tts = OpenAISpeechSynthesizer(
            openai_api_key="tts-secret-value",
            base_url="http://tts.internal/v1",
            sample_rate=None,
            debug=False,
        )
        try:
            await tts.http_client.aclose()
            tts.http_client = httpx.AsyncClient(
                transport=httpx.MockTransport(
                    lambda request: httpx.Response(200, content=source_wav)
                )
            )
            result = await tts.synthesize("Hello world")
        finally:
            await tts.close()

        self.assertEqual(result, source_wav)
        with wave.open(io.BytesIO(result), "rb") as wf:
            self.assertEqual(wf.getframerate(), 44100)
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getnframes(), 22050)

    async def test_resamples_44100hz_wav_to_16000hz_and_frames_pcm_safely(self):
        source_wav = _make_sine_wav(sample_rate=44100, duration_sec=0.5)
        secret_key = "tts-secret-value"
        tts = OpenAISpeechSynthesizer(
            openai_api_key=secret_key,
            base_url="http://tts.internal/v1",
            sample_rate=16000,
            debug=True,
        )
        try:
            await tts.http_client.aclose()
            tts.http_client = httpx.AsyncClient(
                transport=httpx.MockTransport(
                    lambda request: httpx.Response(200, content=source_wav)
                )
            )
            with self.assertLogs("aiavatar", level=logging.INFO) as logs:
                resampled_wav = await tts.synthesize("Hello world")
                base_response = AIAvatarResponse(
                    type="chunk",
                    session_id="sess-1",
                    user_id="user-1",
                    context_id="ctx-1",
                    transaction_id="txn-1",
                    text="Hello world",
                    voice_text="Hello world",
                )
                frames = list(
                    iter_audio_responses(
                        base_response, resampled_wav, chunk_size=4096, debug=True
                    )
                )
        finally:
            await tts.close()

        with wave.open(io.BytesIO(resampled_wav), "rb") as wf:
            self.assertEqual(wf.getframerate(), 16000)
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getcomptype(), "NONE")
            nframes = wf.getnframes()
            expected_pcm = wf.readframes(nframes)

        expected_frames = round(22050 * 16000 / 44100)
        self.assertLessEqual(abs(nframes - expected_frames), 2)
        unpacked = struct.unpack(f"<{nframes}h", expected_pcm)
        self.assertGreater(max(abs(s) for s in unpacked), 10000)

        self.assertGreater(len(frames), 1)
        descriptor, chunks = frames[0], frames[1:]
        self.assertIsNone(descriptor.audio_data)
        self.assertEqual(
            descriptor.metadata["pcm_format"],
            {"sample_rate": 16000, "channels": 1, "sample_width": 2},
        )
        self.assertEqual(descriptor.metadata["audio_frame_count"], nframes)

        reassembled_pcm = b"".join(base64.b64decode(c.audio_data) for c in chunks)
        self.assertEqual(reassembled_pcm, expected_pcm)
        self.assertFalse(reassembled_pcm.startswith(b"RIFF"))

        joined_logs = "\n".join(logs.output)
        self.assertIn("Speech synthesize: Hello world", joined_logs)
        self.assertIn("sample_rate=16000", joined_logs)
        self.assertNotIn(secret_key, joined_logs)
        for chunk in chunks:
            self.assertNotIn(chunk.audio_data, joined_logs)

    async def test_stt_debug_logs_transcript_without_credentials_or_audio(self):
        secret_key = "stt-secret-value"
        stt = OpenAISpeechRecognizer(
            openai_api_key=secret_key,
            base_url="http://stt.internal/v1",
            debug=True,
        )
        try:
            await stt.http_client.aclose()
            stt.http_client = httpx.AsyncClient(
                transport=httpx.MockTransport(
                    lambda request: httpx.Response(200, json={"text": "testing one two"})
                )
            )
            with self.assertLogs("aiavatar", level=logging.INFO) as logs:
                recognized = await stt.transcribe(b"\x10\x20" * 4096)
        finally:
            await stt.close()

        self.assertEqual(recognized, "testing one two")
        joined_logs = "\n".join(logs.output)
        self.assertIn("Recognized: testing one two", joined_logs)
        self.assertNotIn(secret_key, joined_logs)
        self.assertNotIn("RIFF", joined_logs)

    async def test_llm_keeps_debug_disabled_and_never_logs_headers_or_images(self):
        secret_api_key = "chat-secret-api-key"
        secret_header_value = "sensitive-header-token"
        session_key = "agent:sensitive-session"
        image_payload = "data:image/jpeg;base64,/9j/SENSITIVE_CAMERA_IMAGE_PAYLOAD=="
        captured_params = {}

        async def _fake_stream():
            yield types.SimpleNamespace(
                choices=[
                    types.SimpleNamespace(
                        delta=types.SimpleNamespace(
                            content="I see a desk.", tool_calls=None
                        )
                    )
                ]
            )

        async def _fake_create(**kwargs):
            captured_params.update(kwargs)
            return _fake_stream()

        fake_client = types.SimpleNamespace(
            chat=types.SimpleNamespace(
                completions=types.SimpleNamespace(create=_fake_create)
            )
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            llm = ChatGPTService(
                openai_api_key=secret_api_key,
                base_url="http://chat.internal/v1",
                model="test-model",
                db_connection_str=os.path.join(tmpdir, "aiavatar.db"),
                openai_client=fake_client,
                debug=False,
            )

            @llm.edit_chat_completion_params
            def _edit_params(chat_completion_params: dict, context_id: str, user_id: str):
                prepare_voice_request(
                    chat_completion_params, session_key, "[channel:voice]"
                )
                chat_completion_params["extra_headers"]["x-sensitive-auth"] = (
                    secret_header_value
                )

            with self.assertLogs("aiavatar", level=logging.INFO) as logs:
                chunks = [
                    chunk
                    async for chunk in llm.chat_stream(
                        context_id="ctx-1",
                        user_id="user-1",
                        text="What do you see?",
                        files=[{"url": image_payload}],
                    )
                ]

        self.assertTrue(any("I see a desk." in (c.text or "") for c in chunks))
        self.assertEqual(
            captured_params["extra_headers"],
            {
                "x-openclaw-session-key": session_key,
                "x-sensitive-auth": secret_header_value,
            },
        )
        self.assertEqual(
            captured_params["messages"][0]["content"][0]["image_url"]["url"],
            image_payload,
        )

        joined_logs = "\n".join(logs.output)
        self.assertNotIn("Request to ChatGPT", joined_logs)
        self.assertNotIn(secret_api_key, joined_logs)
        self.assertNotIn(secret_header_value, joined_logs)
        self.assertNotIn(session_key, joined_logs)
        self.assertNotIn("x-openclaw-session-key", joined_logs)
        self.assertNotIn("x-sensitive-auth", joined_logs)
        self.assertNotIn(image_payload, joined_logs)
        self.assertNotIn("SENSITIVE_CAMERA_IMAGE_PAYLOAD", joined_logs)


if __name__ == "__main__":
    unittest.main()
