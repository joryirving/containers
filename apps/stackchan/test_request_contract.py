import unittest

from request_contract import prepare_voice_request


class PrepareVoiceRequestTests(unittest.TestCase):
    def test_routes_only_latest_user_turn_and_tags_it(self):
        params = {
            "messages": [
                {"role": "system", "content": "system"},
                {"role": "user", "content": "earlier"},
                {"role": "assistant", "content": "reply"},
                {"role": "user", "content": "latest"},
            ]
        }

        result = prepare_voice_request(params, "agent:test", "[channel:voice]")

        self.assertEqual(result["messages"], [
            {"role": "user", "content": "[channel:voice] latest"}
        ])
        self.assertEqual(result["extra_headers"], {
            "x-openclaw-session-key": "agent:test"
        })


if __name__ == "__main__":
    unittest.main()
