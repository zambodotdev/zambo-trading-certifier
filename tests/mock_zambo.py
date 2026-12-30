"""A mocked Zambo MCP endpoint, in the injectable-opener shape the client
expects: (url, body_bytes, headers, timeout_s) -> response with .status,
.headers.get, .read().

Success responses model the live server's receipt shape (receipt id and
proof URL under _meta["dev.zambo/receipt"], as the Zambo add-ons client
parses them). The refusal response is modeled on the real anonymous
refusal captured from production on 2026-12-30, trimmed: both
secondary_receipt and journal_log refuse with the trial/pass door and a
prepared Day Pass request.
"""

import json

THESIS_ID = "11111111-1111-4111-8111-111111111111"
FILL_ID = "22222222-2222-4222-8222-222222222222"
JOURNAL_THESIS_ID = "33333333-3333-4333-8333-333333333333"
JOURNAL_FILL_ID = "44444444-4444-4444-8444-444444444444"
DAY_PASS_REQUEST_ID = "6b9a41c9-cffe-452e-8998-f61030fb70ee"
CHECKOUT_URL = (
    "https://zambo.dev/api/day-pass/?chat_checkout=TESTTOKEN"
    "&source=quota&quota_handle=zch_test#checkout"
)

REFUSAL_TEXT = (
    "This tool is not part of the free job, but you still have one. "
    "This call did not run yet: it needs the free 72-hour trial. No card, "
    "no account, no reconnecting. "
    f"Prepared Day Pass request {DAY_PASS_REQUEST_ID}: $0.99 for 24 hours. "
    f"Checkout requires explicit approval; nothing has been charged. {CHECKOUT_URL}"
)


class _Response:
    def __init__(self, payload, status=200, headers=None):
        self.status = status
        self.headers = headers or {}
        self._body = payload if isinstance(payload, bytes) else payload.encode("utf-8")

    def read(self):
        return self._body


def _rpc_result(request_id, result):
    return json.dumps({"jsonrpc": "2.0", "id": request_id, "result": result})


def _receipt_result(receipt_id):
    return {
        "content": [{"type": "text", "text": f"Receipt created: {receipt_id}"}],
        "isError": False,
        "_meta": {
            "dev.zambo/receipt": {
                "id": receipt_id,
                "proof_url": f"https://zambo.dev/r/{receipt_id}",
            }
        },
        "structuredContent": {"receipt_id": receipt_id},
    }


class MockZambo:
    """mode="success" writes receipts; mode="refuse" returns the door."""

    def __init__(self, mode="success"):
        self.mode = mode
        self.calls = []  # (tool_name, arguments) in order

    def opener(self, url, body, headers, timeout_s):
        payload = json.loads(body.decode("utf-8"))
        method = payload.get("method")
        request_id = payload.get("id", 0)
        if method == "initialize":
            return _Response(
                _rpc_result(
                    request_id,
                    {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "serverInfo": {"name": "zambo", "version": "4.1.4"},
                    },
                ),
                headers={"Mcp-Session-Id": "mock-session"},
            )
        if method == "notifications/initialized":
            return _Response(b"", status=202)
        if method == "tools/call":
            params = payload.get("params") or {}
            name = params.get("name")
            args = params.get("arguments") or {}
            self.calls.append((name, args))
            if self.mode == "refuse":
                return _Response(
                    _rpc_result(
                        request_id,
                        {
                            "content": [{"type": "text", "text": REFUSAL_TEXT}],
                            "isError": True,
                        },
                    )
                )
            if name == "secondary_receipt":
                rid = THESIS_ID if "PRE-TRADE THESIS" in args.get("output", "") else FILL_ID
                return _Response(_rpc_result(request_id, _receipt_result(rid)))
            if name == "journal_log":
                rid = (
                    JOURNAL_THESIS_ID
                    if args.get("job_id", "").endswith(":thesis_recorded")
                    else JOURNAL_FILL_ID
                )
                return _Response(_rpc_result(request_id, _receipt_result(rid)))
        return _Response(_rpc_result(request_id, {}))
