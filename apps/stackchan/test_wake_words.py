"""Wake-word and direct-invocation behaviour through the real pipeline.

Mirrors the firmware client contract: microphone `data` frames, direct text
invocations (head-pat style) and camera follow-up invocations carrying files.
Wake-word filtering must always reach a terminal frame so the client never
stays in processing mode, and follow-ups within wakeword_timeout stay awake.
"""

import base64
import importlib.util
import json
import os
import queue
import tempfile
import threading
import unittest
import wave
from typing import AsyncGenerator, Dict, List

import httpx

from pipeline import build_pipeline
from tts_guard import GuardedOpenAISpeechSynthesizer

HAS_AIAVATAR = importlib.util.find_spec("aiavatar") is not None
if HAS_AIAVATAR:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect
    from aiavatar.adapter.websocket.server import AIAvatarWebSocketServer
    from aiavatar.sts.llm import LLMResponse, LLMService
    from aiavatar.sts.stt.base import SpeechRecognizerDummy
    from aiavatar.sts.vad.base import SpeechDetector

    from test_tts_guard import _make_wav

WAKE_WORD = "miso"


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
    """Counts invocations; real SQLite context manager so wake-word timeouts work."""

    @property
    def dynamic_tool_name(self) -> str:
        return "unused"

    def __init__(self, db_path: str):
        super().__init__(system_prompt="", model="test", db_connection_str=db_path)
        self.call_count = 0

    async def compose_messages(self, context_id, user_id, text, files=None, system_prompt_params=None):
        return [{"role": "user", "content": text or "(camera)"}]

    async def update_context(self, context_id, user_id, messages, response_text):
        # Record the turn like the real service so get_last_created_at advances
        # and follow-ups inside wakeword_timeout stay awake.
        await self.context_manager.add_histories(
            context_id,
            [*messages, {"role": "assistant", "content": response_text}],
            "chatgpt",
        )

    async def get_llm_stream_response(
        self, context_id, user_id, messages, system_prompt_params=None, tools=None,
        inline_llm_params=None, session_id=None, channel=None
    ) -> AsyncGenerator[LLMResponse, None]:
        self.call_count += 1
        yield LLMResponse(context_id=context_id, text="Acknowledged.")


@unittest.skipUnless(HAS_AIAVATAR, "aiavatar runtime dependencies not installed")
class WakeWordTests(unittest.TestCase):
    maxDiff = None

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

    def _build_server(self, tmpdir: str, wakewords, stt_sample_rate: int = 16000,
                      recording_enabled: bool = False):
        llm = ScriptedLLM(os.path.join(tmpdir, "aiavatar.db"))
        vad = ScriptedVAD()
        stt = SpeechRecognizerDummy(recognized_text="unused")
        tts = GuardedOpenAISpeechSynthesizer(
            openai_api_key="none",
            base_url="http://tts.internal/v1",
            model="bluev3",
            speaker="mia",
            sample_rate=16000,
        )
        settings = {
            "server": {
                "wakewords": wakewords,
                "wakeword_timeout": 60.0,
                "merge_request_threshold": 0.0,
                "merge_request_prefix": "merged: ",
                "timestamp_interval_seconds": 0.0,
                "timestamp_prefix": "$t ",
                "timestamp_timezone": "UTC",
                "invoke_queue_idle_timeout": 10.0,
                "invoke_timeout": 60.0,
                "use_invoke_queue": True,
                "insert_channel_tag": False,
                "debug": False,
            },
            "stt": {"sample_rate": stt_sample_rate},
            "recording": {
                "voice_enabled": recording_enabled,
                "voice_dir": os.path.join(tmpdir, "recorded"),
            },
        }
        sts = build_pipeline(
            settings,
            vad=vad,
            stt=stt,
            llm=llm,
            tts=tts,
            db_path=os.path.join(tmpdir, "aiavatar.db"),
        )
        server = AIAvatarWebSocketServer(
            channel="voice",
            response_audio_chunk_size=4096,
            sts=sts,
            vad=vad,
            stt=stt,
            llm=llm,
            tts=tts,
            debug=False,
        )
        tts.http_client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, headers={"content-type": "audio/wav"},
                                           content=_make_wav(44100, 0.1))
        ))
        app = FastAPI()
        app.include_router(server.get_websocket_router(path="/ws"))
        return app, llm, sts

    def _run_scenario(self, tmpdir: str, wakewords, turns, **build_kwargs):
        """Send each turn over one WebSocket session; return (llm calls, frame types)."""
        app, llm, _ = self._build_server(tmpdir, wakewords=wakewords, **build_kwargs)
        outcome = None
        # The client drop at session close raises WebSocketDisconnect(1000) out of
        # websocket_endpoint, exactly as production logs when the firmware bounces
        # its connection; the app only swallows code-1005 drops. It surfaces while
        # the with-blocks unwind, so results are captured before returning.
        try:
            with TestClient(app) as client, client.websocket_connect("/ws") as ws:
                ws.send_text(json.dumps({
                    "type": "start",
                    "session_id": "sess-1",
                    "user_id": "user-1",
                    "channel": "voice",
                }))
                connected = json.loads(ws.receive_text())
                assert connected["type"] == "connected", connected

                results = []
                for request in turns:
                    ws.send_text(json.dumps(request))
                    message_types = []
                    got_final = False
                    while not got_final:
                        raw = self._recv_with_timeout(ws)
                        assert raw is not None, "no terminal frame received; client stranded"
                        assert isinstance(raw, str), f"non-text frame: {raw!r}"
                        msg = json.loads(raw)
                        message_types.append(msg["type"])
                        if msg["type"] in ("final", "error", "canceled"):
                            got_final = True
                    results.append(message_types)
                outcome = (llm.call_count, results)
        except WebSocketDisconnect:
            pass
        assert outcome is not None, "session dropped before completing all turns"
        return outcome

    def test_asleep_utterance_without_wake_word_terminates_without_llm(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            calls, results = self._run_scenario(
                tmpdir,
                wakewords=[WAKE_WORD],
                turns=[{
                    "type": "data",
                    "session_id": "sess-1",
                    "audio_data": base64.b64encode(b"good evening robot").decode(),
                }],
            )
        self.assertEqual(calls, 0)
        self.assertIn("final", results[0])
        self.assertNotIn("error", results[0])
        self.assertNotIn("chunk", results[0])

    def test_wake_word_utterance_reaches_the_llm(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            calls, results = self._run_scenario(
                tmpdir,
                wakewords=[WAKE_WORD],
                turns=[{
                    "type": "data",
                    "session_id": "sess-1",
                    "audio_data": base64.b64encode(
                        f"hey {WAKE_WORD}, what's the weather?".encode()
                    ).decode(),
                }],
            )
        self.assertEqual(calls, 1)
        self.assertIn("chunk", results[0])
        self.assertIn("final", results[0])
        self.assertNotIn("error", results[0])

    def test_camera_follow_up_inside_timeout_stays_awake(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            calls, results = self._run_scenario(
                tmpdir,
                wakewords=[WAKE_WORD],
                turns=[
                    {
                        "type": "data",
                        "session_id": "sess-1",
                        "audio_data": base64.b64encode(
                            f"hey {WAKE_WORD}, look at this".encode()
                        ).decode(),
                    },
                    {
                        # Direct invocation carrying an image, no wake word needed.
                        "type": "invoke",
                        "session_id": "sess-1",
                        "user_id": "user-1",
                        "text": "what do you see now?",
                        "files": [{"url": "data:image/jpeg;base64,AAAA"}],
                    },
                ],
            )
        self.assertEqual(calls, 2)
        self.assertIn("chunk", results[0])
        self.assertIn("final", results[0])
        self.assertIn("final", results[1])
        self.assertNotIn("error", results[1])

    def test_head_pat_invocation_is_intentional_and_processed_while_asleep(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            calls, results = self._run_scenario(
                tmpdir,
                wakewords=[WAKE_WORD],
                turns=[{
                    "type": "invoke",
                    "session_id": "sess-1",
                    "user_id": "user-1",
                    "text": "head pat",
                }],
            )
        self.assertEqual(calls, 1)
        self.assertIn("chunk", results[0])
        self.assertIn("final", results[0])
        self.assertNotIn("error", results[0])

    def test_camera_invocation_while_asleep_is_intentional_and_processed(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            calls, results = self._run_scenario(
                tmpdir,
                wakewords=[WAKE_WORD],
                turns=[{
                    "type": "invoke",
                    "session_id": "sess-1",
                    "user_id": "user-1",
                    "text": "what do you see?",
                    "files": [{"url": "data:image/jpeg;base64,AAAA"}],
                }],
            )
        self.assertEqual(calls, 1)
        self.assertIn("chunk", results[0])
        self.assertIn("final", results[0])
        self.assertNotIn("error", results[0])

    def test_audio_bearing_invocation_is_still_wake_word_gated(self):
        # Only microphone-free invocations count as intentional device events;
        # audio-bearing turns go through wake-word filtering like ambient speech.
        with tempfile.TemporaryDirectory() as tmpdir:
            calls, results = self._run_scenario(
                tmpdir,
                wakewords=[WAKE_WORD],
                turns=[{
                    "type": "invoke",
                    "session_id": "sess-1",
                    "user_id": "user-1",
                    "text": "transcribe this",
                    "audio_data": base64.b64encode(b"\x00\x00" * 1600).decode(),
                }],
            )
        self.assertEqual(calls, 0)
        self.assertIn("final", results[0])
        self.assertNotIn("error", results[0])
        self.assertNotIn("chunk", results[0])

    def test_voice_recorder_wav_headers_match_configured_sample_rate(self):
        for stt_sample_rate in (16000, 8000):
            with self.subTest(sample_rate=stt_sample_rate):
                with tempfile.TemporaryDirectory() as tmpdir:
                    app, llm, sts = self._build_server(
                        tmpdir, wakewords=None, stt_sample_rate=stt_sample_rate,
                        recording_enabled=True,
                    )
                    self.assertEqual(
                        sts.voice_recorder.sample_rate, stt_sample_rate,
                        "configured STT sample rate must reach the voice recorder",
                    )
                    try:
                        with TestClient(app) as client, client.websocket_connect("/ws") as ws:
                            ws.send_text(json.dumps({
                                "type": "start",
                                "session_id": "sess-1",
                                "user_id": "user-1",
                                "channel": "voice",
                            }))
                            ws.receive_text()
                            ws.send_text(json.dumps({
                                "type": "data",
                                "session_id": "sess-1",
                                "audio_data": base64.b64encode(b"\x00\x00" * 1600).decode(),
                            }))
                            while True:
                                raw = self._recv_with_timeout(ws)
                                assert raw is not None, "no terminal frame received"
                                if json.loads(raw)["type"] in ("final", "error", "canceled"):
                                    break
                    except WebSocketDisconnect:
                        pass

                    recorded = os.listdir(os.path.join(tmpdir, "recorded"))
                    # Only request audio carries the microphone rate; response
                    # voices are stored at the TTS output rate by design.
                    requests = [name for name in recorded if name.endswith("_request.wav")]
                    self.assertTrue(requests, "no request audio recorded")
                    for name in requests:
                        with wave.open(os.path.join(tmpdir, "recorded", name), "rb") as wf:
                            self.assertEqual(wf.getframerate(), stt_sample_rate)
                            self.assertEqual(wf.getnchannels(), 1)
                            self.assertEqual(wf.getsampwidth(), 2)
                            self.assertEqual(wf.getcomptype(), "NONE")

    def test_no_wakewords_keeps_every_utterance_awake(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            calls, results = self._run_scenario(
                tmpdir,
                wakewords=None,
                turns=[
                    {
                        "type": "data",
                        "session_id": "sess-1",
                        "audio_data": base64.b64encode(b"good evening").decode(),
                    },
                    {
                        "type": "data",
                        "session_id": "sess-1",
                        "audio_data": base64.b64encode(b"and again").decode(),
                    },
                ],
            )
        self.assertEqual(calls, 2)
        for types in results:
            self.assertIn("final", types)
            self.assertNotIn("error", types)


if __name__ == "__main__":
    unittest.main()
