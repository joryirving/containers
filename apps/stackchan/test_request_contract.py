import unittest

from request_contract import prepare_voice_request


class PrepareVoiceRequestTests(unittest.TestCase):
    def prepare(self, messages, session_key=None, prefix="[channel:voice]"):
        params = {"messages": messages}
        prepare_voice_request(params, session_key, prefix)
        return params

    def test_routes_only_latest_user_turn_and_tags_it(self):
        params = self.prepare([
            {"role": "system", "content": "system"},
            {"role": "user", "content": "older"},
            {"role": "assistant", "content": "reply"},
            {"role": "user", "content": "latest"},
        ], session_key="agent:demo")

        self.assertEqual(params["messages"], [
            {"role": "user", "content": "[channel:voice] latest"},
        ])
        self.assertEqual(params["extra_headers"], {
            "x-openclaw-session-key": "agent:demo",
        })

    def test_prefixes_multimodal_text_and_preserves_image(self):
        content = [
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,x"}},
            {"type": "text", "text": "describe"},
        ]
        self.prepare([{"role": "user", "content": content}], session_key="agent:demo")

        self.assertEqual(content[0]["type"], "image_url")
        self.assertEqual(content[1]["text"], "[channel:voice] describe")

    def test_adds_text_part_when_multimodal_payload_has_no_text(self):
        content = [{"type": "image_url", "image_url": {"url": "x"}}]
        self.prepare([{"role": "user", "content": content}], session_key="agent:demo")

        self.assertEqual(content[-1], {"type": "text", "text": "[channel:voice]"})

    def test_handles_null_content(self):
        params = self.prepare([{"role": "user", "content": None}], session_key="agent:demo")

        self.assertEqual(params["messages"], [
            {"role": "user", "content": "[channel:voice]"},
        ])

    def test_keeps_full_history_without_session_key(self):
        messages = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
            {"role": "user", "content": "again"},
        ]
        params = self.prepare([*messages])

        self.assertEqual(params["messages"], [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
            {"role": "user", "content": "[channel:voice] again"},
        ])
        self.assertNotIn("extra_headers", params)

    def test_ignores_trailing_non_user_messages(self):
        params = self.prepare([
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "not the prompt"},
        ], session_key="agent:demo")

        self.assertEqual(params["messages"], [
            {"role": "user", "content": "[channel:voice] hello"},
        ])


if __name__ == "__main__":
    unittest.main()
