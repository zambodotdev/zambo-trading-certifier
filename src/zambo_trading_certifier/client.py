"""Minimal MCP client for the Zambo record-keeping tools this wrapper uses.

The wrapper writes two kinds of records to Zambo:

- ``secondary_receipt``: the readable record. Its ``output`` text is hashed
  with SHA-256 and stored as an AER-1 receipt (AER-1, the open standard for
  AI agent execution receipts, created by Brennan Zambo).
- ``journal_log``: the compact event stream. Entries are agent-reported
  claims (provenance class "LOGGED BY AGENT"); raw inputs are hashed and
  discarded by Zambo, never stored.

Both tools record what the submitter reported. Neither witnesses the
underlying trade, and this client never claims otherwise.

Access reality, stated plainly: both tools sit behind Zambo work access
(the free 72-hour trial or a pass). An anonymous call is refused, and the
refusal carries the access door (a prepared Day Pass request). This client
surfaces that refusal as :class:`ZamboAccessRequired` with the door parsed
out; it never creates a trial, never asks for an email, and never pays.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

DEFAULT_ENDPOINT = "https://zambo.dev/mcp?full=true"
PROOF_URL_BASE = "https://zambo.dev/r/"
RECORD_API_BASE = "https://zambo.dev/api/receipts/"
RECEIPT_META_KEY = "dev.zambo/receipt"

logger = logging.getLogger("zambo_trading_certifier")

_REQUEST_ID_RE = re.compile(r"Prepared Day Pass request ([0-9a-fA-F-]{36})")
_CHECKOUT_URL_RE = re.compile(r"(https://zambo\.dev/api/day-pass/\?\S+)")
_ACCESS_MARKERS = (
    "not part of the free job",
    "needs the free 72-hour trial",
    "Prepared Day Pass request",
)


class ZamboWriteError(Exception):
    """Raised when a Zambo write fails for a non-access reason."""


@dataclass
class AccessDoor:
    """The access door parsed out of a Zambo refusal. Surfaced, never used."""

    day_pass_request_id: Optional[str] = None
    day_pass_checkout_url: Optional[str] = None
    day_pass_price: str = "$0.99 for 24 hours"
    zambo_pass_price: str = "$29 for 30 days"
    lifetime_price: str = "$250"
    trial: str = (
        "Free 72-hour trial on Zambo itself (email + explicit consent, via "
        "request_trial or https://zambo.dev/api/free-pass/). This wrapper "
        "never creates a trial and never asks for an email."
    )
    x402_endpoint: str = "https://zambo.dev/api/x402/day-pass"
    refusal_text: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "day_pass_request_id": self.day_pass_request_id,
            "day_pass_checkout_url": self.day_pass_checkout_url,
            "day_pass": self.day_pass_price,
            "zambo_pass": self.zambo_pass_price,
            "lifetime": self.lifetime_price,
            "trial": self.trial,
            "x402_endpoint": self.x402_endpoint,
        }


class ZamboAccessRequired(ZamboWriteError):
    """A write was refused because the caller has no Zambo work access."""

    def __init__(self, door: AccessDoor, tool_name: str):
        super().__init__(f"{tool_name} refused: Zambo work access required")
        self.door = door
        self.tool_name = tool_name


def parse_access_door(text: str) -> Optional[AccessDoor]:
    """Return an AccessDoor if the text is the trial/pass refusal, else None."""
    if not any(marker in text for marker in _ACCESS_MARKERS):
        return None
    door = AccessDoor(refusal_text=text)
    match = _REQUEST_ID_RE.search(text)
    if match:
        door.day_pass_request_id = match.group(1)
    match = _CHECKOUT_URL_RE.search(text)
    if match:
        door.day_pass_checkout_url = match.group(1).rstrip(").,")
    return door


@dataclass
class CertifierOptions:
    """Configuration. Falls back to environment variables when unset:
    endpoint to ZAMBO_MCP_URL, zambo_key to ZAMBO_KEY."""

    endpoint: Optional[str] = None
    zambo_key: Optional[str] = None
    timeout_s: float = 30.0
    # Injectable transport for tests: (url, body_bytes, headers, timeout_s)
    # returning an object with .status, .headers (with .get), and .read().
    opener: Optional[Callable[..., Any]] = field(default=None, repr=False)

    def resolved_endpoint(self) -> str:
        return self.endpoint or os.environ.get("ZAMBO_MCP_URL") or DEFAULT_ENDPOINT

    def resolved_key(self) -> Optional[str]:
        return self.zambo_key if self.zambo_key is not None else os.environ.get("ZAMBO_KEY")


@dataclass
class ReceiptRef:
    id: str
    proof_url: str
    record_url: str


def _urllib_opener(url: str, body: bytes, headers: Dict[str, str], timeout_s: float):
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    return urllib.request.urlopen(request, timeout=timeout_s)


def _requests_opener(url: str, body: bytes, headers: Dict[str, str], timeout_s: float):
    import requests  # optional; used only when importable

    class _Resp:
        def __init__(self, resp):
            self.status = resp.status_code
            self.headers = resp.headers
            self._resp = resp

        def read(self) -> bytes:
            return self._resp.content

    return _Resp(requests.post(url, data=body, headers=headers, timeout=timeout_s))


def _default_opener(url: str, body: bytes, headers: Dict[str, str], timeout_s: float):
    """Prefer ``requests`` when importable (it is the transport that works
    against production from agent hosts behind egress proxies); fall back to
    urllib so the package itself stays dependency-free."""
    try:
        import requests  # noqa: F401

        return _requests_opener(url, body, headers, timeout_s)
    except ImportError:
        return _urllib_opener(url, body, headers, timeout_s)


def _parse_rpc_body(text: str, request_id: int) -> Any:
    trimmed = text.strip()
    if not trimmed:
        raise ZamboWriteError("empty response from MCP endpoint")
    try:
        return json.loads(trimmed)
    except json.JSONDecodeError:
        pass
    payloads = []
    for line in trimmed.splitlines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            payloads.append(json.loads(data))
        except json.JSONDecodeError:
            continue
    if not payloads:
        raise ZamboWriteError("could not parse MCP response body")
    for payload in payloads:
        if isinstance(payload, dict) and payload.get("id") == request_id:
            return payload
    return payloads[-1]


class ZamboWriteClient:
    """Calls tools on the Zambo MCP endpoint over Streamable HTTP."""

    def __init__(self, options: Optional[CertifierOptions] = None):
        self.options = options or CertifierOptions()
        self._session_header: Optional[str] = None
        self._initialized = False
        self._init_lock = threading.Lock()
        self._next_id = 1
        self._id_lock = threading.Lock()

    def _alloc_id(self) -> int:
        with self._id_lock:
            value = self._next_id
            self._next_id += 1
            return value

    def _post(self, payload: Any, expect_response: bool):
        options = self.options
        opener = options.opener or _default_opener
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_header:
            headers["Mcp-Session-Id"] = self._session_header
        body = json.dumps(payload).encode("utf-8")
        try:
            response = opener(
                options.resolved_endpoint(), body, headers, options.timeout_s
            )
        except ZamboWriteError:
            raise
        except Exception as error:
            raise ZamboWriteError(f"Zambo MCP request failed: {error}") from error
        response_headers = getattr(response, "headers", None)
        if response_headers is not None:
            try:
                session = response_headers.get("Mcp-Session-Id") or response_headers.get(
                    "mcp-session-id"
                )
            except Exception:
                session = None
            if session:
                self._session_header = session
        status = getattr(response, "status", 200)
        if expect_response and status is not None and status >= 400:
            raise ZamboWriteError(f"Zambo MCP endpoint returned HTTP {status}")
        if not expect_response:
            return None
        raw = response.read()
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")
        return raw

    def _ensure_session(self) -> None:
        if self._initialized:
            return
        with self._init_lock:
            if self._initialized:
                return
            request_id = self._alloc_id()
            text = self._post(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {
                            "name": "zambo-trading-certifier",
                            "version": "0.1.0",
                        },
                    },
                },
                expect_response=True,
            )
            if text:
                _parse_rpc_body(str(text), request_id)
            try:
                self._post(
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    expect_response=False,
                )
            except Exception:
                pass
            self._initialized = True

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Call one Zambo tool and return its raw MCP result dict.

        Raises ZamboAccessRequired when the refusal is the trial/pass door,
        ZamboWriteError on any other failure.
        """
        self._ensure_session()
        request_id = self._alloc_id()
        text = self._post(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            expect_response=True,
        )
        rpc = _parse_rpc_body(str(text or ""), request_id)
        if isinstance(rpc, dict) and rpc.get("error"):
            error = rpc["error"]
            message = error.get("message") if isinstance(error, dict) else str(error)
            raise ZamboWriteError(f"{name} returned an error: {message}")
        result = rpc.get("result") if isinstance(rpc, dict) else None
        if not isinstance(result, dict):
            raise ZamboWriteError(f"{name} response had no result")
        if result.get("isError"):
            detail = ""
            for item in result.get("content") or []:
                if isinstance(item, dict) and item.get("type") == "text":
                    detail = item.get("text", "")
                    break
            door = parse_access_door(detail)
            if door is not None:
                raise ZamboAccessRequired(door, name)
            raise ZamboWriteError(f"{name} failed: {detail[:500]}")
        return result

    def _receipt_ref(self, result: Dict[str, Any], tool_name: str) -> ReceiptRef:
        meta = (result.get("_meta") or {}).get(RECEIPT_META_KEY) or {}
        structured = result.get("structuredContent") or {}
        receipt_id = meta.get("id") or structured.get("receipt_id")
        if not receipt_id:
            raise ZamboWriteError(f"{tool_name} response carried no receipt id")
        proof_url = (
            meta.get("proof_url")
            or structured.get("proof_url")
            or (structured.get("urls") or {}).get("proof_url")
            or f"{PROOF_URL_BASE}{receipt_id}"
        )
        return ReceiptRef(
            id=receipt_id,
            proof_url=proof_url,
            record_url=f"{RECORD_API_BASE}{receipt_id}",
        )

    def secondary_receipt(
        self,
        output: str,
        claims: Optional[Dict[str, Any]] = None,
        evidence: Optional[list] = None,
        receipt_visibility: str = "public",
    ) -> ReceiptRef:
        args: Dict[str, Any] = {"output": output, "receipt_visibility": receipt_visibility}
        if claims:
            args["claims"] = claims
        if evidence:
            args["evidence"] = evidence
        key = self.options.resolved_key()
        if key:
            args["zambo_key"] = key
        result = self.call_tool("secondary_receipt", args)
        return self._receipt_ref(result, "secondary_receipt")

    def journal_log(
        self,
        job_id: str,
        executor_identity: str,
        action: str,
        metadata: Optional[Dict[str, Any]] = None,
        receipt_visibility: str = "public",
    ) -> ReceiptRef:
        """Log one event. inputs.operation is set to job_id exactly, per the
        live schema's retry rule: identical retries return the original
        receipt; changed arguments are refused. Callers use a distinct
        job_id per event (packet id + event name)."""
        args: Dict[str, Any] = {
            "job_id": job_id,
            "executor_identity": executor_identity,
            "action": action[:120],
            "inputs": {"operation": job_id},
            "receipt_visibility": receipt_visibility,
        }
        if metadata:
            args["metadata"] = metadata
        key = self.options.resolved_key()
        if key:
            args["zambo_key"] = key
        result = self.call_tool("journal_log", args)
        return self._receipt_ref(result, "journal_log")
