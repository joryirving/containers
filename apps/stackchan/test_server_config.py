import unittest

from server_config import (
    DEFAULT_DEBUG,
    DEFAULT_INVOKE_TIMEOUT,
    DEFAULT_VAD_SEGMENT_SILENCE_THRESHOLD,
    parse_bool,
    parse_optional_positive_int,
    parse_positive_float,
    resolve_provider_key,
    same_origin,
)


class ProviderKeyTests(unittest.TestCase):
    def test_explicit_provider_key_wins(self):
        self.assertEqual(
            resolve_provider_key("chat-key", "none", "http://stt.internal/v1", "http://chat.internal/v1", "STT"),
            "none",
        )

    def test_chat_key_is_inherited_only_for_the_same_origin(self):
        self.assertEqual(
            resolve_provider_key("chat-key", None, "https://api.openai.com/v1", "https://api.openai.com/v1", "STT"),
            "chat-key",
        )

    def test_missing_key_for_split_provider_fails_with_configuration_error(self):
        with self.assertRaises(SystemExit) as ctx:
            resolve_provider_key(
                "chat-key", None, "http://stt.internal/v1", "http://chat.internal/v1", "STT"
            )
        self.assertIn("STT_API_KEY", str(ctx.exception))

    def test_same_origin_ignores_path_and_treats_implicit_default_ports_as_explicit(self):
        self.assertTrue(same_origin("https://api.openai.com:443/v1", "https://api.openai.com/other"))
        self.assertTrue(same_origin("http://stt.internal/v1", "http://stt.internal:80"))

    def test_same_port_is_required_for_the_same_hostname(self):
        self.assertFalse(same_origin("http://stt.internal:8080/v1", "http://stt.internal/v1"))
        self.assertFalse(same_origin("https://stt.internal:8443/v1", "https://stt.internal/v1"))

    def test_scheme_is_part_of_the_origin(self):
        self.assertFalse(same_origin("https://stt.internal/v1", "http://stt.internal/v1"))
        self.assertFalse(same_origin("wss://stt.internal/v1", "ws://stt.internal/v1"))


class OptionalConfigParsingTests(unittest.TestCase):
    def test_tts_sample_rate_defaults_to_none_and_parses_positive_integers(self):
        self.assertIsNone(parse_optional_positive_int(None, "TTS_SAMPLE_RATE"))
        self.assertIsNone(parse_optional_positive_int("", "TTS_SAMPLE_RATE"))
        self.assertEqual(parse_optional_positive_int("16000", "TTS_SAMPLE_RATE"), 16000)
        self.assertEqual(parse_optional_positive_int(" 24000 ", "TTS_SAMPLE_RATE"), 24000)

    def test_tts_sample_rate_rejects_invalid_values(self):
        for raw in ("0", "-16000", "16000.5", "16_000", "abc", "true", "   "):
            with self.subTest(raw=raw):
                with self.assertRaises(SystemExit) as ctx:
                    parse_optional_positive_int(raw, "TTS_SAMPLE_RATE")
                self.assertIn("TTS_SAMPLE_RATE", str(ctx.exception))

    def test_positive_float_preserves_defaults_and_parses_valid_values(self):
        self.assertEqual(
            parse_positive_float(None, "INVOKE_TIMEOUT", DEFAULT_INVOKE_TIMEOUT),
            60.0,
        )
        self.assertEqual(
            parse_positive_float("", "INVOKE_TIMEOUT", DEFAULT_INVOKE_TIMEOUT),
            60.0,
        )
        self.assertEqual(
            parse_positive_float("180", "INVOKE_TIMEOUT", DEFAULT_INVOKE_TIMEOUT),
            180.0,
        )
        self.assertEqual(
            parse_positive_float(
                None,
                "VAD_SEGMENT_SILENCE_THRESHOLD",
                DEFAULT_VAD_SEGMENT_SILENCE_THRESHOLD,
            ),
            0.05,
        )
        self.assertEqual(
            parse_positive_float(
                "0.25",
                "VAD_SEGMENT_SILENCE_THRESHOLD",
                DEFAULT_VAD_SEGMENT_SILENCE_THRESHOLD,
            ),
            0.25,
        )

    def test_positive_float_rejects_non_positive_non_finite_and_malformed_values(self):
        for name in ("INVOKE_TIMEOUT", "VAD_SEGMENT_SILENCE_THRESHOLD"):
            for raw in ("0", "-1", "-0.05", "nan", "inf", "-inf", "1_00", "abc", "   "):
                with self.subTest(name=name, raw=raw):
                    with self.assertRaises(SystemExit) as ctx:
                        parse_positive_float(raw, name, 1.0)
                    self.assertIn(name, str(ctx.exception))

    def test_debug_bool_preserves_default_and_parses_valid_values(self):
        self.assertFalse(parse_bool(None, "DEBUG", DEFAULT_DEBUG))
        self.assertFalse(parse_bool("", "DEBUG", DEFAULT_DEBUG))
        for raw in ("1", "true", "TRUE", "yes", "on", " True "):
            with self.subTest(truthy=raw):
                self.assertTrue(parse_bool(raw, "DEBUG", DEFAULT_DEBUG))
        for raw in ("0", "false", "FALSE", "no", "off", " False "):
            with self.subTest(falsy=raw):
                self.assertFalse(parse_bool(raw, "DEBUG", DEFAULT_DEBUG))

    def test_debug_bool_rejects_unrecognized_values(self):
        for raw in ("ture", "2", "debug", "enabled", "   "):
            with self.subTest(raw=raw):
                with self.assertRaises(SystemExit) as ctx:
                    parse_bool(raw, "DEBUG", DEFAULT_DEBUG)
                self.assertIn("DEBUG", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
