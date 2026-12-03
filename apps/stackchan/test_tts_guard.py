import asyncio
import base64
import concurrent.futures
import importlib.util
import io
import json
import logging
import math
import os
import queue
import struct
import tempfile
import threading
import unittest
import wave
from typing import AsyncGenerator, Dict, List

import httpx

from tts_guard import GuardedOpenAISpeechSynthesizer, _validate_wav

HAS_AIAVATAR = importlib.util.find_spec("aiavatar") is not None
if HAS_AIAVATAR:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect
    from aiavatar.adapter.websocket.server import AIAvatarWebSocketServer
    from aiavatar.sts.llm import LLMResponse, LLMService
    from aiavatar.sts.stt.base import SpeechRecognizerDummy
    from aiavatar.sts.vad.base import SpeechDetector


def _make_wav(sample_rate: int = 44100, duration_sec: float = 0.25) -> bytes:
    frame_count = int(sample_rate * duration_sec)
    samples = [
        int(12000 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate))
        for i in range(frame_count)
    ]
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buf.getvalue()


VALID_44K_WAV = _make_wav()
BLUETTS_400_JSON = json.dumps({
    "error": {
        "message": "input has no words to speak",
        "type": "invalid_request_error",
        "param": "input",
        "code": None,
    }
}).encode()
MALFORMED_200_HTML = b"<html>502 Bad Gateway</html>"
TRUNCATED_200_WAV = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00"


class ValidateWavTests(unittest.TestCase):
    def test_accepts_uncompressed_pcm_wav(self):
        self.assertIsNone(_validate_wav(VALID_44K_WAV))

    def test_rejects_empty_and_non_wav_payloads(self):
        for payload in (b"", b"{\"error\": \"no words\"}", b"<html>err</html>"):
            with self.subTest(payload=payload):
                self.assertIsNotNone(_validate_wav(payload))

    def test_rejects_truncated_wav(self):
        self.assertIsNotNone(_validate_wav(TRUNCATED_200_WAV))


@unittest.skipUnless(HAS_AIAVATAR, "aiavatar runtime dependencies not installed")
class GuardedGenerateTests(unittest.IsolatedAsyncioTestCase):
    def _tts_with_responses(self, responses) -> GuardedOpenAISpeechSynthesizer:
        pending = list(responses)

        def handler(request: httpx.Request) -> httpx.Response:
            item = pending.pop(0)
            if isinstance(item, Exception):
                raise item
            status, content_type, body = item
            return httpx.Response(status, headers={"content-type": content_type}, content=body)

        tts = GuardedOpenAISpeechSynthesizer(
            openai_api_key="none",
            base_url="http://tts.internal/v1",
            model="bluev3",
            speaker="mia",
            sample_rate=16000,
        )
        tts.http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        return tts

    async def test_successful_wav_is_returned_and_resampled_to_sample_rate(self):
        tts = self._tts_with_responses([(200, "audio/wav", VALID_44K_WAV)])
        try:
            audio = await tts.synthesize("Hello")
        finally:
            await tts.close()
        self.assertNotEqual(audio, VALID_44K_WAV)
        with wave.open(io.BytesIO(audio), "rb") as wf:
            self.assertEqual(wf.getframerate(), 16000)
            self.assertEqual(wf.getcomptype(), "NONE")

    async def test_http_error_response_is_dropped_with_metadata_only_log(self):
        tts = self._tts_with_responses([(400, "application/json", BLUETTS_400_JSON)])
        try:
            with self.assertLogs("tts_guard", level=logging.WARNING) as logs:
                audio = await tts.synthesize("👀")
        finally:
            await tts.close()
        self.assertEqual(audio, b"")
        joined = "\n".join(logs.output)
        self.assertIn("status=400", joined)
        self.assertIn("content_type=application/json", joined)
        self.assertIn("bytes=", joined)
        # Provider bodies and synthesis text never reach the diagnostics.
        self.assertNotIn("input has no words to speak", joined)
        self.assertNotIn("👀", joined)

    async def test_malformed_200_response_is_dropped_with_diagnostic_log(self):
        tts = self._tts_with_responses([(200, "text/html", MALFORMED_200_HTML)])
        try:
            with self.assertLogs("tts_guard", level=logging.WARNING) as logs:
                audio = await tts.synthesize("Broken")
        finally:
            await tts.close()
        self.assertEqual(audio, b"")
        joined = "\n".join(logs.output)
        self.assertIn("status=200", joined)
        self.assertIn("payload is not a RIFF/WAVE container", joined)

    async def test_truncated_wav_200_response_is_dropped_with_diagnostic_log(self):
        tts = self._tts_with_responses([(200, "audio/wav", TRUNCATED_200_WAV)])
        try:
            with self.assertLogs("tts_guard", level=logging.WARNING) as logs:
                audio = await tts.synthesize("Truncated")
        finally:
            await tts.close()
        self.assertEqual(audio, b"")
        self.assertIn("invalid WAV data", "\n".join(logs.output))

    async def test_transport_error_is_dropped_with_diagnostic_log(self):
        tts = self._tts_with_responses([httpx.ConnectError("connection refused")])
        try:
            with self.assertLogs("tts_guard", level=logging.WARNING) as logs:
                audio = await tts.synthesize("Unreachable")
        finally:
            await tts.close()
        self.assertEqual(audio, b"")
        self.assertIn("TTS request to", "\n".join(logs.output))


@unittest.skipUnless(HAS_AIAVATAR, "aiavatar runtime dependencies not installed")
class SessionRecoveryTests(unittest.TestCase):
    """A failed TTS response mid-turn must not strand the WebSocket client.

    Replays the deployed 0.2.0 failure: consecutive utterances where the
    middle TTS response is BlueTTS's 400 for an emoji-only chunk.
    """

    def _recv_with_timeout(self, ws, timeout: float = 2.0):
        received: queue.Queue = queue.Queue()

        def worker():
            try:
                received.put(ws.receive_text())
            except Exception as exc:  # noqa: BLE001
                received.put(exc)

        threading.Thread(target=worker, daemon=True).start()
        try:
            return received.get(timeout=timeout)
        except queue.Empty:
            return None

    def test_consecutive_utterances_work_after_failed_tts(self):
        self._exercise_utterances()

    def test_invalid_cache_regenerates_and_delivers_final(self):
        self._exercise_utterances(invalid_cache=True)

    def _exercise_utterances(self, invalid_cache=False):
        responses = [
            (200, "audio/wav", VALID_44K_WAV),
            (200, "audio/wav", VALID_44K_WAV),
            (400, "application/json", BLUETTS_400_JSON),
            (200, "audio/wav", VALID_44K_WAV),
            (200, "audio/wav", VALID_44K_WAV),
        ]
        pending = list(responses if not invalid_cache else [(200, "audio/wav", VALID_44K_WAV)] * 5)
        requests = []

        def tts_handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            item = pending.pop(0)
            if isinstance(item, Exception):
                raise item
            status, content_type, body = item
            return httpx.Response(status, headers={"content-type": content_type}, content=body)

        class ScriptedVAD(SpeechDetector):
            def __init__(self):
                super().__init__(sample_rate=16000)
                self._session_data: Dict[str, Dict] = {}

            async def process_samples(self, samples: bytes, session_id: str) -> bool:
                import asyncio

                text = samples.decode("utf-8")
                asyncio.create_task(self._execute_on_speech_detected(
                    b"\x00\x00" * 1600, text, {}, 0.1, session_id
                ))
                return False

            async def process_stream(self, input_stream, session_id: str):
                pass

            async def finalize_session(self, session_id: str):
                self._session_data.pop(session_id, None)

            def get_session_data(self, session_id: str, key: str):
                return self._session_data.get(session_id, {}).get(key)

            def set_session_data(self, session_id: str, key: str, value, create_session: bool = False):
                if create_session:
                    self._session_data.setdefault(session_id, {})
                if session_id in self._session_data:
                    self._session_data[session_id][key] = value

        class ScriptedLLM(LLMService):
            @property
            def dynamic_tool_name(self) -> str:
                return "unused"

            def __init__(self, db_path: str):
                super().__init__(system_prompt="", model="test", db_connection_str=db_path)

            async def compose_messages(self, context_id, user_id, text, files=None, system_prompt_params=None):
                return [{"role": "user", "content": text}]

            async def update_context(self, context_id, user_id, messages, response_text):
                pass

            async def get_llm_stream_response(
                self, context_id, user_id, messages, system_prompt_params=None, tools=None,
                inline_llm_params=None, session_id=None, channel=None
            ) -> AsyncGenerator[LLMResponse, None]:
                yield LLMResponse(context_id=context_id, text="The camera is doing great.")
                yield LLMResponse(context_id=context_id, text=" 👀")

        class NullPerformanceRecorder:
            def record(self, performance):
                pass

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmpdir:
            server = AIAvatarWebSocketServer(
                channel="voice",
                db_connection_str=os.path.join(tmpdir, "aiavatar.db"),
                voice_recorder_dir=os.path.join(tmpdir, "recorded"),
                voice_recorder_enabled=False,
                response_audio_chunk_size=4096,
                vad=ScriptedVAD(),
                stt=SpeechRecognizerDummy(recognized_text="unused"),
                llm=ScriptedLLM(os.path.join(tmpdir, "aiavatar.db")),
                tts=GuardedOpenAISpeechSynthesizer(
                    openai_api_key="none",
                    base_url="http://tts.internal/v1",
                    model="bluev3",
                    speaker="mia",
                    sample_rate=16000,
                    cache_dir=os.path.join(tmpdir, "cache") if invalid_cache else None,
                ),
                performance_recorder=NullPerformanceRecorder(),
                use_invoke_queue=True,
            )
            tts = server.sts.tts
            tts.http_client = httpx.AsyncClient(transport=httpx.MockTransport(tts_handler))
            if invalid_cache:
                async def seed_cache():
                    key = await tts.make_synthesis_cache_key("The camera is doing great.", None, None)
                    await tts.write_cache(key, MALFORMED_200_HTML)
                    return key

                cache_key = asyncio.run(seed_cache())

            app = FastAPI()
            app.include_router(server.get_websocket_router(path="/ws"))

            with TestClient(app) as client:
                # The client drop at the end raises WebSocketDisconnect(1000) out of
                # websocket_endpoint, exactly as production logs when the firmware
                # bounces its connection; the app only swallows code-1005 drops.
                try:
                    with client.websocket_connect("/ws") as ws:
                        ws.send_text(json.dumps({
                            "type": "start",
                            "session_id": "sess-1",
                            "user_id": "user-1",
                            "channel": "voice",
                        }))
                        connected = json.loads(ws.receive_text())
                        self.assertEqual(connected["type"], "connected")

                        for utterance in ("first utterance", "second utterance", "third utterance"):
                            ws.send_text(json.dumps({
                                "type": "data",
                                "session_id": "sess-1",
                                "audio_data": base64.b64encode(utterance.encode()).decode(),
                            }))
                            message_types = []
                            sample_rates = set()
                            got_final = False
                            while not got_final:
                                raw = self._recv_with_timeout(ws)
                                self.assertIsNotNone(raw, f"{utterance}: no terminal frame received")
                                self.assertIsInstance(raw, str, f"{utterance}: {raw!r}")
                                msg = json.loads(raw)
                                message_types.append(msg["type"])
                                pcm_format = (msg.get("metadata") or {}).get("pcm_format")
                                if pcm_format:
                                    sample_rates.add(pcm_format["sample_rate"])
                                if msg["type"] in ("final", "error", "canceled"):
                                    got_final = True
                            self.assertIn("final", message_types, message_types)
                            self.assertNotIn("error", message_types, message_types)
                            self.assertEqual(sample_rates, {16000})
                except WebSocketDisconnect:
                    pass
            if invalid_cache:
                self.assertTrue(requests, "invalid cache entry did not trigger regeneration")
                with open(os.path.join(tts.cache_dir, f"{cache_key}.{tts.cache_ext}"), "rb") as cache_file:
                    self.assertIsNone(_validate_wav(cache_file.read()))


if __name__ == "__main__":
    unittest.main()
