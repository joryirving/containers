"""Configuration layer behaviour: precedence, validation, and upstream mapping.

The mapping test binds every resolved component kwarg set against the pinned
aiavatar constructor signatures, so any drift between the documented settings
table and upstream parameters fails here.
"""

import inspect
import textwrap
import unittest

import yaml

from runtime_config import load_config_file, resolve_settings

HAS_AIAVATAR = None
try:
    from aiavatar.adapter.websocket.server import AIAvatarWebSocketServer
    from aiavatar.sts.llm.chatgpt import ChatGPTService
    from aiavatar.sts.stt.openai import OpenAISpeechRecognizer
    from aiavatar.sts.tts.openai import OpenAISpeechSynthesizer
    from aiavatar.sts.vad.stream import SileroStreamSpeechDetector
    from aiavatar.sts.vad.base import SpeechDetectorDummy
    from pipeline import build_pipeline

    HAS_AIAVATAR = True
except ImportError:
    HAS_AIAVATAR = False

BASE_ENV = {"OPENAI_API_KEY": "test-key"}

FULL_CONFIG = textwrap.dedent("""\
    server:
      channel: voice
      response_audio_chunk_size: 8192
      send_voiced: true
      mute_on_barge_in: true
      insert_channel_tag:
        - voice
        - [dispatch, voice_tag]
      wakewords: [miso, stackchan]
      wakeword_timeout: 45.0
      merge_request_threshold: 1.5
      timestamp_interval_seconds: 0
      timestamp_prefix: "Now: "
      timestamp_timezone: America/Edmonton
      invoke_timeout: 120
      invoke_queue_idle_timeout: 5.0
      use_invoke_queue: true
      debug: true
    vad:
      sample_rate: 16000
      chunk_size: 512
      silence_duration_threshold: 0.6
      segment_silence_threshold: 0.08
      max_duration: 15.0
      min_duration: 0.3
      min_text_length: 3
      speech_probability_threshold: 0.6
      volume_db_threshold: -45.0
      on_recording_started_min_duration: 1.0
      on_recording_started_min_text_length: 1
      use_vad_iterator: true
      preroll_buffer_count: 3
      model_pool_size: 1
    stt:
      model: whisper-large
      language: en
      alternative_languages: [de]
      sample_rate: 16000
      min_data_length: 2048
      timeout: 20.0
      max_connections: 10
      max_keepalive_connections: 5
    llm:
      model: gpt-test
      system_prompt: You are a helpful robot.
      temperature: 0.4
      reasoning_effort: low
      enable_tool_filtering: false
      extra_body:
        metadata:
          tier: voice
      initial_messages:
        - role: system
          content: Be concise.
        - role: assistant
          content: Understood.
      split_chars: ["。", "!"]
      option_split_chars: [";"]
      option_split_threshold: 30
      split_on_control_tags: false
      voice_text_tag: answer
      use_dynamic_tools: false
    tts:
      model: tts-custom
      speaker: nova
      instructions: Speak warmly.
      audio_format: wav
      sample_rate: 16000
      timeout: 30.0
      max_connections: 8
      max_keepalive_connections: 4
      cache_dir: /data/tts-cache
      cache_ext: wav
      style_mapper:
        happy: warm
    recording:
      voice_enabled: true
      voice_dir: /data/recorded
""")


class ResolveSettingsTests(unittest.TestCase):
    def test_defaults_reproduce_previous_env_only_behaviour(self):
        settings = resolve_settings(BASE_ENV)
        self.assertEqual(settings["server"]["response_audio_chunk_size"], 4096)
        self.assertEqual(settings["server"]["invoke_timeout"], 60.0)
        self.assertEqual(settings["server"]["merge_request_threshold"], 3.0)
        self.assertEqual(settings["server"]["use_invoke_queue"], True)
        self.assertEqual(settings["server"]["channel"], "voice")
        self.assertIsNone(settings["server"]["wakewords"])
        self.assertEqual(settings["vad"]["segment_silence_threshold"], 0.05)
        self.assertEqual(settings["vad"]["use_vad_iterator"], True)
        self.assertEqual(settings["stt"]["model"], "gpt-transcribe")
        self.assertEqual(settings["stt"]["language"], "en")
        self.assertEqual(settings["llm"]["model"], "gpt-5.6-terra")
        self.assertEqual(settings["tts"]["model"], "tts-1")
        self.assertEqual(settings["tts"]["speaker"], "sage")
        self.assertIsNone(settings["tts"]["sample_rate"])
        self.assertEqual(settings["tts"]["audio_format"], "wav")
        self.assertFalse(settings["recording"]["voice_enabled"])

    def test_environment_overrides_yaml_and_yaml_overrides_defaults(self):
        yaml_config = yaml.safe_load("server:\n  invoke_timeout: 120\n  debug: true\n")
        # YAML only: applied over defaults.
        settings = resolve_settings(dict(BASE_ENV), yaml_config)
        self.assertEqual(settings["server"]["invoke_timeout"], 120.0)
        self.assertTrue(settings["server"]["debug"])
        self.assertEqual(settings["server"]["response_audio_chunk_size"], 4096)
        # Explicit env wins over YAML.
        env = {**BASE_ENV, "INVOKE_TIMEOUT": "180", "DEBUG": "false"}
        settings = resolve_settings(env, yaml_config)
        self.assertEqual(settings["server"]["invoke_timeout"], 180.0)
        self.assertFalse(settings["server"]["debug"])
        # Legacy env vars keep working without YAML.
        env = {**BASE_ENV, "TTS_SAMPLE_RATE": "16000", "AUDIO_CHUNK_SIZE": "2048"}
        settings = resolve_settings(env)
        self.assertEqual(settings["tts"]["sample_rate"], 16000)
        self.assertEqual(settings["server"]["response_audio_chunk_size"], 2048)

    def test_unknown_sections_and_keys_fail_by_name_only(self):
        with self.assertRaises(SystemExit) as ctx:
            resolve_settings(BASE_ENV, {"camera": {"enabled": True}})
        self.assertIn("unknown configuration section 'camera'", str(ctx.exception))
        with self.assertRaises(SystemExit) as ctx:
            resolve_settings(BASE_ENV, {"server": {"api_key": "sk-super-secret"}})
        message = str(ctx.exception)
        self.assertIn("server.api_key", message)
        # Values are never echoed back, so a misplaced credential cannot leak.
        self.assertNotIn("sk-super-secret", message)

    def test_invalid_values_fail_with_type_messages_and_collect(self):
        with self.assertRaises(SystemExit) as ctx:
            resolve_settings(BASE_ENV, {
                "vad": {"sample_rate": "fast"},
                "tts": {"sample_rate": -16000},
                "server": {"wakeword_timeout": 0, "port": 99999, "debug": "maybe"},
                "llm": {"temperature": "warm", "extra_body": [1, 2]},
                "stt": {"language": ["en"]},
            })
        message = str(ctx.exception)
        for fragment in (
            "vad.sample_rate must be an integer",
            "tts.sample_rate must be a positive integer",
            "server.wakeword_timeout must be a positive number",
            "server.port must be a TCP port",
            "server.debug must be a boolean",
            "llm.temperature must be a number",
            "llm.extra_body must be a mapping",
            "stt.language must be a non-empty string",
        ):
            self.assertIn(fragment, message)

    def test_tts_extra_body_omits_default_voice_and_preserves_request_fields(self):
        extra = {"language": "English", "voice": None}
        settings = resolve_settings(BASE_ENV, {"tts": {"extra_body": extra}})
        self.assertEqual(settings["tts"]["extra_body"], extra)
        self.assertIsNone(resolve_settings(BASE_ENV)["tts"]["extra_body"])
        for key in ("model", "input", "instructions", "response_format", "voice"):
            with self.subTest(key=key), self.assertRaisesRegex(SystemExit, "tts.extra_body"):
                resolve_settings(BASE_ENV, {"tts": {"extra_body": {key: "override"}}})

    def test_incompatible_combinations_fail_at_startup(self):
        with self.assertRaises(SystemExit) as ctx:
            resolve_settings(BASE_ENV, {"tts": {"audio_format": "mp3"}})
        self.assertIn("tts.audio_format must be 'wav'", str(ctx.exception))
        with self.assertRaises(SystemExit) as ctx:
            resolve_settings(BASE_ENV, {"vad": {"sample_rate": 16000, "chunk_size": 1024}})
        self.assertIn("vad.chunk_size must be 512 samples", str(ctx.exception))
        with self.assertRaises(SystemExit) as ctx:
            resolve_settings(BASE_ENV, {"vad": {"sample_rate": 8000, "chunk_size": 512}})
        self.assertIn("or 256 at 8000", str(ctx.exception))
        with self.assertRaises(SystemExit) as ctx:
            resolve_settings(BASE_ENV, {
                "vad": {"sample_rate": 16000, "chunk_size": 512},
                "stt": {"sample_rate": 24000},
            })
        self.assertIn("stt.sample_rate must match vad.sample_rate", str(ctx.exception))
        with self.assertRaises(SystemExit) as ctx:
            resolve_settings(BASE_ENV, {"server": {"timestamp_timezone": "Mars/Olympus"}})
        self.assertIn("server.timestamp_timezone", str(ctx.exception))
        with self.assertRaises(SystemExit) as ctx:
            resolve_settings(BASE_ENV, {"server": {"insert_channel_tag": ["a", ["a", "b"]]}})
        self.assertIn("duplicate channel names", str(ctx.exception))
        with self.assertRaises(SystemExit) as ctx:
            resolve_settings(BASE_ENV, {"vad": {"channels": 2}})
        self.assertIn("vad.channels must be 1", str(ctx.exception))

    def test_response_audio_chunk_size_validated_identically_for_env_and_yaml(self):
        # Frame alignment: chunks feed iter_audio_responses, which cuts mono
        # 16-bit PCM, so byte counts must be positive multiples of 2.
        for source, config in (
            ("env", {"AUDIO_CHUNK_SIZE": "0"}),
            ("env", {"AUDIO_CHUNK_SIZE": "-4096"}),
            ("env", {"AUDIO_CHUNK_SIZE": "4097"}),
            ("yaml", {"server": {"response_audio_chunk_size": 0}}),
            ("yaml", {"server": {"response_audio_chunk_size": -4096}}),
            ("yaml", {"server": {"response_audio_chunk_size": 4097}}),
        ):
            with self.subTest(source=source, config=config):
                environ = {**BASE_ENV, **config} if source == "env" else dict(BASE_ENV)
                file_config = config if source == "yaml" else None
                with self.assertRaises(SystemExit) as ctx:
                    resolve_settings(environ, file_config)
                self.assertIn(
                    "server.response_audio_chunk_size must be a positive multiple of 2 bytes",
                    str(ctx.exception),
                )
        for value in ("4096", "8192", "2"):
            settings = resolve_settings({**BASE_ENV, "AUDIO_CHUNK_SIZE": value})
            self.assertEqual(settings["server"]["response_audio_chunk_size"], int(value))

    def test_yaml_numbers_reject_nan_and_infinity(self):
        for key_path, raw in (
            ("llm.temperature", ".nan"),
            ("llm.temperature", ".inf"),
            ("llm.temperature", "-.inf"),
            ("server.invoke_timeout", ".inf"),
            ("server.merge_request_threshold", ".nan"),
            ("server.wakeword_timeout", ".inf"),
            ("vad.volume_db_threshold", "-.inf"),
            ("vad.silence_duration_threshold", ".nan"),
            ("tts.timeout", ".inf"),
        ):
            section, name = key_path.split(".")
            with self.subTest(key=key_path, raw=raw):
                with self.assertRaises(SystemExit) as ctx:
                    resolve_settings(BASE_ENV, {section: {name: yaml.safe_load(raw)}})
                self.assertIn(f"{key_path} must be a finite number", str(ctx.exception))

    def test_unsafe_yaml_and_bad_files_fail_cleanly(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            unsafe = tmpdir + "/unsafe.yaml"
            with open(unsafe, "w") as config_file:
                config_file.write("server: !!python/object/apply:os.system ['echo pwned']")
            with self.assertRaises(SystemExit) as ctx:
                load_config_file(unsafe)
            self.assertIn("not valid YAML", str(ctx.exception))

            missing = tmpdir + "/missing.yaml"
            with self.assertRaises(SystemExit) as ctx:
                load_config_file(missing)
            self.assertIn("cannot be read", str(ctx.exception))

            scalar = tmpdir + "/scalar.yaml"
            with open(scalar, "w") as config_file:
                config_file.write("just-a-string")
            with self.assertRaises(SystemExit) as ctx:
                load_config_file(scalar)
            self.assertIn("must contain a mapping", str(ctx.exception))

            empty = tmpdir + "/empty.yaml"
            open(empty, "w").close()
            self.assertEqual(load_config_file(empty), {})


@unittest.skipUnless(HAS_AIAVATAR, "aiavatar runtime dependencies not installed")
class UpstreamMappingTests(unittest.TestCase):
    """Every documented setting must bind to the pinned upstream constructors."""

    def test_full_configuration_resolves_and_binds_to_upstream_signatures(self):
        settings = resolve_settings(BASE_ENV, yaml.safe_load(FULL_CONFIG))

        self.assertEqual(settings["server"]["wakewords"], ["miso", "stackchan"])
        self.assertEqual(settings["server"]["insert_channel_tag"],
                         ["voice", ("dispatch", "voice_tag")])
        pipeline = build_pipeline(
            settings, vad=SpeechDetectorDummy(), stt=object(), llm=object(), tts=object(), db_path=":memory:"
        )
        self.assertEqual(pipeline.insert_channel_tag,
                         ["voice", ("dispatch", "voice_tag")])
        self.assertEqual(settings["server"]["merge_request_threshold"], 1.5)
        self.assertEqual(settings["server"]["timestamp_interval_seconds"], 0.0)
        self.assertEqual(settings["vad"]["segment_silence_threshold"], 0.08)
        self.assertEqual(settings["stt"]["alternative_languages"], ["de"])
        self.assertEqual(settings["llm"]["extra_body"], {"metadata": {"tier": "voice"}})
        self.assertEqual(settings["llm"]["initial_messages"][0]["role"], "system")
        self.assertEqual(settings["tts"]["style_mapper"], {"happy": "warm"})
        self.assertEqual(settings["tts"]["cache_dir"], "/data/tts-cache")

        vad_kwargs = {
            key: value
            for key, value in settings["vad"].items()
        }
        vad_kwargs["speech_recognizer"] = None
        vad_kwargs["hub_cache_path"] = "/opt/silero-vad"
        inspect.signature(SileroStreamSpeechDetector.__init__).bind(object(), **vad_kwargs)

        stt_kwargs = {"openai_api_key": "k", **settings["stt"]}
        inspect.signature(OpenAISpeechRecognizer.__init__).bind(object(), **stt_kwargs)

        llm_kwargs = {"openai_api_key": "k", "db_connection_str": "/tmp/x.db", **settings["llm"]}
        inspect.signature(ChatGPTService.__init__).bind(object(), **llm_kwargs)

        tts_kwargs = {"openai_api_key": "k", **settings["tts"]}
        tts_kwargs.pop("extra_body")
        inspect.signature(OpenAISpeechSynthesizer.__init__).bind(object(), **tts_kwargs)

        server_kwargs = {**settings["server"], "vad": None, "stt": None, "llm": None,
                         "tts": None, "api_key": None, "db_connection_str": "/tmp/x.db"}
        server_kwargs.pop("host")
        server_kwargs.pop("port")
        server_kwargs.pop("debug")
        inspect.signature(AIAvatarWebSocketServer.__init__).bind(object(), **server_kwargs)

    def test_documented_settings_all_map_to_upstream_parameters(self):
        settings = resolve_settings(BASE_ENV)
        server_params = set(inspect.signature(AIAvatarWebSocketServer.__init__).parameters)
        vad_params = set(inspect.signature(SileroStreamSpeechDetector.__init__).parameters)
        stt_params = set(inspect.signature(OpenAISpeechRecognizer.__init__).parameters)
        llm_params = set(inspect.signature(ChatGPTService.__init__).parameters)
        tts_params = set(inspect.signature(OpenAISpeechSynthesizer.__init__).parameters)

        for key in ("host", "port"):
            self.assertNotIn(key, server_params | vad_params)  # uvicorn bind, ours

        for name in settings["vad"]:
            self.assertIn(name, vad_params, f"vad.{name} is not an upstream parameter")
        for name in settings["stt"]:
            self.assertIn(name, stt_params, f"stt.{name} is not an upstream parameter")
        for name in settings["llm"]:
            self.assertIn(name, llm_params, f"llm.{name} is not an upstream parameter")
        for name in settings["tts"].keys() - {"extra_body"}:
            self.assertIn(name, tts_params, f"tts.{name} is not an upstream parameter")
        for name, value in settings["server"].items():
            if name in ("host", "port"):
                continue
            self.assertIn(name, server_params, f"server.{name} is not an upstream parameter")
        for name in ("voice_enabled", "voice_dir"):
            self.assertIn(
                {"voice_enabled": "voice_recorder_enabled", "voice_dir": "voice_recorder_dir"}[name],
                server_params,
            )


if __name__ == "__main__":
    unittest.main()
