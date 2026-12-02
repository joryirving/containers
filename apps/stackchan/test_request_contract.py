import unittest

from request_contract import prepare_voice_request


class PrepareVoiceRequestTests(unittest.TestCase):
    def prepare(self, messages):
        params = {"messages": messages}
        prepare_voice_request(params, "agent:main:voice-test", "[channel:voice]")
        return params

    def test_prefixes_plain_text_and_keeps_only_latest_user_message(self):
        params = self.prepare([
            {"role": "system", "content": "system"},
            {"role": "user", "content": "older"},
            {"role": "assistant", "content": "old reply"},
            {"role": "user", "content": "latest"},
        ])

        self.assertEqual(params["messages"], [
            {"role": "user", "content": "[channel:voice] latest"},
        ])

    def test_prefixes_multimodal_text_and_preserves_image(self):
        content = [
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,x"}},
            {"type": "text", "text": "describe"},
        ]
        params = self.prepare([{"role": "user", "content": content}])

        self.assertEqual(content[0]["type"], "image_url")
        self.assertEqual(content[1]["text"], "[channel:voice] describe")
        self.assertEqual(params["messages"][0]["content"], content)

    def test_adds_text_part_when_multimodal_payload_has_no_text(self):
        content = [{"type": "image_url", "image_url": {"url": "x"}}]
        self.prepare([{"role": "user", "content": content}])

        self.assertEqual(content[-1], {"type": "text", "text": "[channel:voice]"})

    def test_handles_null_content(self):
        params = self.prepare([{"role": "user", "content": None}])

        self.assertEqual(params["messages"], [
            {"role": "user", "content": "[channel:voice]"},
        ])

    def test_ignores_trailing_non_user_messages(self):
        params = self.prepare([
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "not the prompt"},
        ])

        self.assertEqual(params["messages"], [
            {"role": "user", "content": "[channel:voice] hello"},
        ])

    def test_sets_session_header_contract(self):
        params = self.prepare([{"role": "user", "content": "hello"}])

        self.assertEqual(params["extra_headers"], {
            "x-openclaw-session-key": "agent:main:voice-test",
        })


if __name__ == "__main__":
    unittest.main()
