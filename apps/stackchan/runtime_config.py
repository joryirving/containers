"""Validated runtime configuration for the voice server.

Configuration precedence per setting: explicit environment variable, then
CONFIG_FILE YAML, then the container default. The YAML layer exists so
AIAvatarKit settings can be adjusted without a container release; every
documented key maps onto a constructor parameter of the pinned aiavatar
version or the local speech adapter.

Credentials are never read from YAML: API keys and the WebSocket bearer token
stay environment-injected, so the configuration file stays free of secrets and
validation errors can safely name keys without echoing values.
"""

import math
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import yaml

from server_config import (
    DEFAULT_DEBUG,
    DEFAULT_INVOKE_TIMEOUT,
    DEFAULT_VAD_SEGMENT_SILENCE_THRESHOLD,
    parse_bool,
    parse_optional_positive_int,
    parse_positive_float,
)

CONFIG_FILE_ENV = "CONFIG_FILE"

# Silero VAD processes fixed windows: exactly 512 samples at 16 kHz or 256 at 8 kHz.
_VAD_RATE_CHUNK_COMBOS = {(16000, 512), (8000, 256)}

# iter_audio_responses frames mono 16-bit PCM; byte chunks must align to the frame.
_PCM_MONO16_FRAME_BYTES = 2

_TTS_AUDIO_FORMATS = ("wav", "mp3", "opus", "aac", "flac")

_ERROR_HINT = "see the configuration reference in the image README"


@dataclass(frozen=True)
class Setting:
    """One upstream constructor parameter exposed through env/YAML/defaults."""

    key: str
    default: object
    env: str | None = None
    parse_env: object = None  # callable(raw_str, key) -> value
    parse_yaml: object = None  # callable(value, key) -> value


def _yaml_bool(value, key):
    if not isinstance(value, bool):
        raise ValueError(f"{key} must be a boolean")
    return value


def _yaml_int(value, key):
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{key} must be an integer")
    return value


def _yaml_pos_int(value, key):
    value = _yaml_int(value, key)
    if value <= 0:
        raise ValueError(f"{key} must be a positive integer")
    return value


def _yaml_nonneg_int(value, key):
    value = _yaml_int(value, key)
    if value < 0:
        raise ValueError(f"{key} must be a non-negative integer")
    return value


def _yaml_number(value, key):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"{key} must be a number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{key} must be a finite number")
    return float(value)


def _yaml_pos_number(value, key):
    value = _yaml_number(value, key)
    if value <= 0:
        raise ValueError(f"{key} must be a positive number")
    return value


def _yaml_nonneg_number(value, key):
    value = _yaml_number(value, key)
    if value < 0:
        raise ValueError(f"{key} must be zero or a positive number")
    return value


def _yaml_nullable_number(value, key):
    if value is None:
        return None
    return _yaml_number(value, key)


def _yaml_float01(value, key):
    value = _yaml_number(value, key)
    if not 0.0 < value < 1.0:
        raise ValueError(f"{key} must be strictly between 0 and 1")
    return value


def _yaml_str(value, key):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a non-empty string")
    return value


def _yaml_nullable_str(value, key):
    if value is None:
        return None
    return _yaml_str(value, key)


def _yaml_str_list(value, key):
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ValueError(f"{key} must be a list of non-empty strings")
    return value


def _yaml_nullable_str_list(value, key):
    if value is None:
        return None
    return _yaml_str_list(value, key)


def _yaml_str_or_str_list(value, key):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return _yaml_str_list(value, key)
    raise ValueError(f"{key} must be a string or a list of strings")


def _yaml_nullable_str_or_str_list(value, key):
    if value is None:
        return None
    return _yaml_str_or_str_list(value, key)


def _yaml_choice(choices):
    def parse(value, key):
        if value not in choices:
            raise ValueError(f"{key} must be one of: {', '.join(choices)}")
        return value

    return parse


def _yaml_mapping(value, key):
    if not isinstance(value, dict):
        raise ValueError(f"{key} must be a mapping")

    def jsonable(node, depth):
        if depth > 4:
            raise ValueError(f"{key} must not nest more than 4 levels deep")
        if node is None or isinstance(node, (bool, int, float, str)):
            return
        if isinstance(node, list):
            if len(node) > 32:
                raise ValueError(f"{key} lists are limited to 32 items")
            for item in node:
                jsonable(item, depth + 1)
            return
        if isinstance(node, dict):
            if len(node) > 32:
                raise ValueError(f"{key} mappings are limited to 32 keys")
            for name, item in node.items():
                if not isinstance(name, str):
                    raise ValueError(f"{key} mapping keys must be strings")
                jsonable(item, depth + 1)
            return
        raise ValueError(f"{key} must contain only JSON-compatible scalars, lists and mappings")

    jsonable(value, 0)
    return value


def _tts_extra_body(value, key):
    value = _yaml_mapping(value, key)
    if value.keys() & {"model", "input", "instructions", "response_format"}:
        raise ValueError(f"{key} cannot override model, input, instructions or response_format")
    if "voice" in value and value["voice"] is not None:
        raise ValueError(f"{key}.voice must be null to disable named voices; use tts.speaker for a name")
    return value


def _yaml_str_mapping(value, key):
    value = _yaml_mapping(value, key)
    for name, item in value.items():
        if not isinstance(item, str):
            raise ValueError(f"{key} must map strings to strings")
    return value


def _yaml_message_list(value, key):
    if value is None:
        return None
    if not isinstance(value, list) or not value:
        raise ValueError(f"{key} must be a non-empty list of messages")
    for message in value:
        if not isinstance(message, dict) or set(message) != {"role", "content"}:
            raise ValueError(f"{key} entries must be mappings with exactly role and content")
        if message["role"] not in ("system", "user", "assistant"):
            raise ValueError(f"{key} roles must be system, user or assistant")
        if not isinstance(message["content"], str):
            raise ValueError(f"{key} content must be a string")
    return value


def _yaml_port(value, key):
    value = _yaml_int(value, key)
    if not 0 < value < 65536:
        raise ValueError(f"{key} must be a TCP port between 1 and 65535")
    return value


def _yaml_channel_tag_config(value, key):
    if isinstance(value, bool):
        return value
    if not isinstance(value, list) or not value:
        raise ValueError(f"{key} must be a boolean or a non-empty list of channel rules")
    names = []
    for rule in value:
        if isinstance(rule, str):
            names.append(rule)
        elif isinstance(rule, list) and len(rule) == 2 and all(isinstance(p, str) and p for p in rule):
            names.append(rule[0])
        else:
            raise ValueError(f"{key} rules must be channel names or [channel, tag_name] pairs")
    if len(names) != len(set(names)):
        raise ValueError(f"{key} contains duplicate channel names")
    return [tuple(rule) if isinstance(rule, list) else rule for rule in value]


def _env_str(raw, key):
    return raw


def _env_int(raw, key):
    try:
        return int(raw.strip())
    except ValueError:
        raise ValueError(f"{key} must be an integer") from None


def _env_chunk_size(raw, key):
    return _validate_chunk_size(_env_int(raw, key), key)


def _yaml_chunk_size(value, key):
    return _validate_chunk_size(_yaml_int(value, key), key)


def _validate_chunk_size(value, key):
    if value <= 0 or value % _PCM_MONO16_FRAME_BYTES:
        raise ValueError(
            f"{key} must be a positive multiple of {_PCM_MONO16_FRAME_BYTES} bytes "
            "(the mono 16-bit PCM frame clients play)"
        )
    return value


def _env_pos_float(raw, key):
    return parse_positive_float(raw, key, 1.0)


def _env_bool(raw, key):
    return parse_bool(raw, key, False)


def build_settings() -> list[Setting]:
    """Every documented setting; constructor targets are listed in the README."""
    return [
        # server -> AIAvatarWebSocketServer (+ uvicorn bind address)
        Setting("server.host", "0.0.0.0", env="WS_HOST", parse_env=_env_str, parse_yaml=_yaml_str),
        Setting("server.port", 8000, env="WS_PORT", parse_env=_env_int, parse_yaml=_yaml_port),
        Setting("server.channel", "voice", parse_yaml=_yaml_str),
        Setting("server.response_audio_chunk_size", 4096, env="AUDIO_CHUNK_SIZE",
                parse_env=_env_chunk_size, parse_yaml=_yaml_chunk_size),
        Setting("server.send_voiced", False, parse_yaml=_yaml_bool),
        Setting("server.mute_on_barge_in", False, parse_yaml=_yaml_bool),
        Setting("server.insert_channel_tag", False, parse_yaml=_yaml_channel_tag_config),
        Setting("server.wakewords", None, parse_yaml=_yaml_nullable_str_list),
        Setting("server.wakeword_timeout", 60.0, parse_yaml=_yaml_pos_number),
        Setting("server.merge_request_threshold", 3.0, parse_yaml=_yaml_nonneg_number),
        Setting("server.merge_request_prefix",
                "$Previous user's request and your response have been canceled. "
                "Please respond again to the following request:\n\n",
                parse_yaml=_yaml_str),
        Setting("server.timestamp_interval_seconds", 0.0, parse_yaml=_yaml_nonneg_number),
        Setting("server.timestamp_prefix", "$Current date and time: ", parse_yaml=_yaml_str),
        Setting("server.timestamp_timezone", "UTC", parse_yaml=_yaml_str),
        Setting("server.invoke_timeout", DEFAULT_INVOKE_TIMEOUT, env="INVOKE_TIMEOUT",
                parse_env=_env_pos_float, parse_yaml=_yaml_pos_number),
        Setting("server.invoke_queue_idle_timeout", 10.0, parse_yaml=_yaml_pos_number),
        Setting("server.use_invoke_queue", True, parse_yaml=_yaml_bool),
        Setting("server.debug", DEFAULT_DEBUG, env="DEBUG", parse_env=_env_bool, parse_yaml=_yaml_bool),
        # vad -> SileroStreamSpeechDetector
        Setting("vad.sample_rate", 16000, parse_yaml=_yaml_pos_int),
        Setting("vad.channels", 1, parse_yaml=_yaml_pos_int),
        Setting("vad.chunk_size", 512, parse_yaml=_yaml_pos_int),
        Setting("vad.model_pool_size", 1, parse_yaml=_yaml_pos_int),
        Setting("vad.preroll_buffer_count", 5, parse_yaml=_yaml_nonneg_int),
        Setting("vad.silence_duration_threshold", 0.5, parse_yaml=_yaml_pos_number),
        Setting("vad.segment_silence_threshold", DEFAULT_VAD_SEGMENT_SILENCE_THRESHOLD,
                env="VAD_SEGMENT_SILENCE_THRESHOLD", parse_env=_env_pos_float, parse_yaml=_yaml_pos_number),
        Setting("vad.max_duration", 10.0, parse_yaml=_yaml_pos_number),
        Setting("vad.min_duration", 0.2, parse_yaml=_yaml_pos_number),
        Setting("vad.min_text_length", 2, parse_yaml=_yaml_nonneg_int),
        Setting("vad.speech_probability_threshold", 0.5, parse_yaml=_yaml_float01),
        Setting("vad.volume_db_threshold", None, parse_yaml=_yaml_nullable_number),
        Setting("vad.on_recording_started_min_duration", 1.5, parse_yaml=_yaml_pos_number),
        Setting("vad.on_recording_started_min_text_length", 2, parse_yaml=_yaml_nonneg_int),
        Setting("vad.use_vad_iterator", True, parse_yaml=_yaml_bool),
        # stt -> OpenAISpeechRecognizer
        Setting("stt.base_url", None, env="STT_BASE_URL", parse_env=_env_str, parse_yaml=_yaml_str),
        Setting("stt.model", "gpt-transcribe", env="STT_MODEL", parse_env=_env_str, parse_yaml=_yaml_str),
        Setting("stt.language", "en", env="STT_LANGUAGE", parse_env=_env_str, parse_yaml=_yaml_str),
        Setting("stt.alternative_languages", None, parse_yaml=_yaml_nullable_str_list),
        Setting("stt.sample_rate", 16000, parse_yaml=_yaml_pos_int),
        Setting("stt.min_data_length", 4096, parse_yaml=_yaml_nonneg_int),
        Setting("stt.timeout", 10.0, parse_yaml=_yaml_pos_number),
        Setting("stt.max_connections", 100, parse_yaml=_yaml_pos_int),
        Setting("stt.max_keepalive_connections", 20, parse_yaml=_yaml_nonneg_int),
        # llm -> ChatGPTService
        Setting("llm.base_url", None, env="OPENAI_BASE_URL", parse_env=_env_str, parse_yaml=_yaml_str),
        Setting("llm.model", "gpt-5.6-terra", env="OPENAI_MODEL", parse_env=_env_str, parse_yaml=_yaml_str),
        Setting("llm.system_prompt", None, parse_yaml=_yaml_nullable_str),
        Setting("llm.temperature", None, parse_yaml=_yaml_nullable_number),
        Setting("llm.reasoning_effort", None, parse_yaml=_yaml_nullable_str),
        Setting("llm.enable_tool_filtering", True, parse_yaml=_yaml_bool),
        Setting("llm.extra_body", None, parse_yaml=_yaml_mapping),
        Setting("llm.initial_messages", None, parse_yaml=_yaml_message_list),
        Setting("llm.split_chars", None, parse_yaml=_yaml_nullable_str_list),
        Setting("llm.option_split_chars", None, parse_yaml=_yaml_nullable_str_list),
        Setting("llm.option_split_threshold", 50, parse_yaml=_yaml_nonneg_int),
        Setting("llm.split_on_control_tags", True, parse_yaml=_yaml_bool),
        Setting("llm.voice_text_tag", None, parse_yaml=_yaml_nullable_str_or_str_list),
        Setting("llm.terminal_voice_text_tag", None, parse_yaml=_yaml_nullable_str),
        Setting("llm.use_dynamic_tools", False, parse_yaml=_yaml_bool),
        Setting("llm.shared_context_ids", None, parse_yaml=_yaml_nullable_str_list),
        Setting("tts.base_url", None, env="TTS_BASE_URL", parse_env=_env_str, parse_yaml=_yaml_str),
        Setting("tts.model", "tts-1", env="TTS_MODEL", parse_env=_env_str, parse_yaml=_yaml_str),
        Setting("tts.speaker", "sage", env="TTS_VOICE", parse_env=_env_str, parse_yaml=_yaml_str),
        Setting("tts.instructions", None, parse_yaml=_yaml_nullable_str),
        Setting("tts.extra_body", None, parse_yaml=_tts_extra_body),
        Setting("tts.style_mapper", None, parse_yaml=_yaml_str_mapping),
        Setting("tts.audio_format", "wav", parse_yaml=_yaml_choice(_TTS_AUDIO_FORMATS)),
        Setting("tts.sample_rate", None, env="TTS_SAMPLE_RATE",
                parse_env=parse_optional_positive_int, parse_yaml=_yaml_pos_int),
        Setting("tts.timeout", 10.0, parse_yaml=_yaml_pos_number),
        Setting("tts.max_connections", 100, parse_yaml=_yaml_pos_int),
        Setting("tts.max_keepalive_connections", 20, parse_yaml=_yaml_nonneg_int),
        Setting("tts.cache_dir", None, parse_yaml=_yaml_nullable_str),
        Setting("tts.cache_ext", "wav", parse_yaml=_yaml_str),
        # recording -> voice recorder wiring on the pipeline
        Setting("recording.voice_enabled", False, env="VOICE_RECORDER_ENABLED",
                parse_env=_env_bool, parse_yaml=_yaml_bool),
        Setting("recording.voice_dir", "/data/recorded_voices", env="RECORDING_DIR",
                parse_env=_env_str, parse_yaml=_yaml_str),
    ]


_SETTINGS_BY_SECTION: dict[str, dict[str, Setting]] | None = None


def _settings_index() -> dict[str, dict[str, Setting]]:
    global _SETTINGS_BY_SECTION
    if _SETTINGS_BY_SECTION is None:
        index: dict[str, dict[str, Setting]] = {}
        for setting in build_settings():
            section, name = setting.key.split(".", 1)
            index.setdefault(section, {})[name] = setting
        _SETTINGS_BY_SECTION = index
    return _SETTINGS_BY_SECTION


def load_config_file(path: str) -> dict:
    """Safe-load a YAML configuration file, rejecting anything but plain mappings."""
    try:
        with open(path, "rb") as config_file:
            document = yaml.safe_load(config_file)
    except yaml.YAMLError as exc:
        raise SystemExit(f"configuration file {path} is not valid YAML: {_yaml_error(exc)}") from None
    except OSError as exc:
        raise SystemExit(f"configuration file {path} cannot be read: {exc.strerror or exc}") from None
    if document is None:
        return {}
    if not isinstance(document, dict):
        raise SystemExit(f"configuration file {path} must contain a mapping of sections")
    return document


def _yaml_error(exc: Exception) -> str:
    lines = [line for line in str(exc).splitlines() if line.strip()]
    return lines[0] if lines else "parse error"


def resolve_settings(environ, file_config: dict | None = None) -> dict[str, dict]:
    """Resolve every setting via env > YAML > default, validating as we go.

    Values are never echoed in errors: keys name the problem, types explain it.
    """
    file_config = file_config or {}
    known = _settings_index()

    for section in file_config:
        if section not in known:
            raise SystemExit(
                f"unknown configuration section '{section}'; valid sections: "
                f"{', '.join(sorted(known))}; {_ERROR_HINT}"
            )
    for section, settings in known.items():
        for name in file_config.get(section, {}):
            if name not in settings:
                raise SystemExit(f"unknown configuration key '{section}.{name}'; {_ERROR_HINT}")

    resolved: dict[str, dict] = {section: {} for section in known}
    errors: list[str] = []
    for section, settings in known.items():
        for name, setting in settings.items():
            override = environ.get(setting.env) if setting.env else None
            yaml_value = file_config.get(section, {}).get(name)
            try:
                if override is not None and override != "":
                    resolved[section][name] = setting.parse_env(override, setting.key)
                elif yaml_value is not None:
                    resolved[section][name] = setting.parse_yaml(yaml_value, setting.key)
                else:
                    resolved[section][name] = setting.default
            except ValueError as exc:
                source = f"environment {setting.env}" if override else f"configuration {section}.{name}"
                errors.append(f"{source}: {exc}")
    if errors:
        raise SystemExit("invalid configuration:\n  - " + "\n  - ".join(errors))

    _validate_combinations(resolved)
    return resolved


def _validate_combinations(settings: dict[str, dict]) -> None:
    vad, tts = settings["vad"], settings["tts"]
    if tts["audio_format"] != "wav":
        raise SystemExit(
            "tts.audio_format must be 'wav': responses are framed as raw PCM for the "
            "WebSocket client, and any other format is neither decodable nor playable there"
        )
    if vad["channels"] != 1:
        raise SystemExit(
            "vad.channels must be 1: clients stream mono PCM16 microphone audio"
        )
    combo = (vad["sample_rate"], vad["chunk_size"])
    if combo not in _VAD_RATE_CHUNK_COMBOS:
        raise SystemExit(
            "vad.chunk_size must be 512 samples at vad.sample_rate 16000, or 256 at 8000 "
            f"(got {vad['sample_rate']} Hz with chunk {vad['chunk_size']})"
        )
    if vad["min_duration"] >= vad["max_duration"]:
        raise SystemExit("vad.min_duration must be shorter than vad.max_duration")
    if vad["sample_rate"] != settings["stt"]["sample_rate"]:
        raise SystemExit(
            "stt.sample_rate must match vad.sample_rate: recognition audio is framed "
            "with the STT rate while VAD slices it at the VAD rate"
        )
    try:
        ZoneInfo(settings["server"]["timestamp_timezone"])
    except Exception:
        raise SystemExit(
            f"server.timestamp_timezone must be an IANA timezone name "
            f"(got {settings['server']['timestamp_timezone']!r})"
        ) from None
