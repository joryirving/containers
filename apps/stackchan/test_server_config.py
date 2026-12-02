import unittest

from server_config import resolve_provider_key, same_origin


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

    def test_same_origin_ignores_path_and_default_ports(self):
        self.assertTrue(same_origin("https://api.openai.com:443/v1", "https://api.openai.com/other"))
        self.assertFalse(same_origin("http://stt.internal/v1", "http://chat.internal/v1"))
        self.assertFalse(same_origin("https://stt.internal/v1", "http://stt.internal/v1"))


if __name__ == "__main__":
    unittest.main()
