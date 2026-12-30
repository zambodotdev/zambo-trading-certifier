import unittest
from unittest.mock import patch

from zambo_trading_certifier import server


class ServerShapeTests(unittest.TestCase):
    def test_initialize_and_tools_list_exactly_two_tools(self):
        init = server.handle_request(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        )
        self.assertEqual(init["result"]["serverInfo"]["name"], "zambo-trading-certifier")
        listing = server.handle_request(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        )
        names = [tool["name"] for tool in listing["result"]["tools"]]
        self.assertEqual(names, ["certify_trade_record", "verify_trade_record"])
        for tool in listing["result"]["tools"]:
            # The honesty boundary rides in the descriptions themselves.
            description = tool["description"]
            self.assertIn("submitter-reported", description)
            self.assertTrue(
                "does not prove" in description or "never proves" in description,
                f"no proof boundary in description of {tool['name']}",
            )

    def test_unknown_tool_errors(self):
        response = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "place_trade", "arguments": {}},
            }
        )
        self.assertIn("error", response)

    def test_verify_call_end_to_end_with_patched_fetch(self):
        verdict = {
            "overall": "match",
            "records": [
                {
                    "receipt_id": "1cb0828a-7da4-4b53-8b6e-fa4d5121c10a",
                    "status": "match",
                    "detail": "Local recompute matches the committed digest.",
                }
            ],
            "reconciliation_checklist": [],
            "honesty": {"proves": "P", "does_not_prove": "D"},
        }
        with patch.object(server, "verify_receipts", return_value=verdict) as mocked:
            response = server.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "verify_trade_record",
                        "arguments": {
                            "receipt_id": "1cb0828a-7da4-4b53-8b6e-fa4d5121c10a"
                        },
                    },
                }
            )
        mocked.assert_called_once()
        result = response["result"]
        self.assertFalse(result["isError"])
        self.assertEqual(result["structuredContent"]["overall"], "match")
        self.assertIn("MATCH", result["content"][0]["text"])

    def test_verify_call_without_target_errors_cleanly(self):
        response = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "verify_trade_record", "arguments": {}},
            }
        )
        self.assertTrue(response["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
