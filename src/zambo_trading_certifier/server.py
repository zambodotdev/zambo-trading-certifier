"""MCP server exposing exactly two tools: certify_trade_record and
verify_trade_record.

Transport: newline-delimited JSON-RPC 2.0 over stdio, the shape MCP hosts
(Claude, Cursor, and the Apify/LobeHub MCP shelves) speak. No third-party
dependencies; the server is this file plus the client, verify, and
certifier modules.

Honesty is in the tool descriptions themselves, because the description is
what an agent reads before it calls: the records are submitter-reported,
the packet proves the saved records were not changed, and it never proves
a fill happened.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, Optional

from .certifier import certify
from .client import CertifierOptions, ZamboWriteClient
from .verify import (
    extract_receipt_id,
    packet_receipt_ids,
    verify_receipts,
)

SERVER_NAME = "zambo-trading-certifier"
SERVER_VERSION = "0.1.0"
PROTOCOL_VERSION = "2025-03-26"

CERTIFY_DESCRIPTION = (
    "Record a trading agent's pre-trade thesis and its reported order/fill "
    "as two linked AER-1 verifiable receipts on Zambo, and return them as "
    "one portable track-record packet (receipt ids + public verify links). "
    "The thesis is written first; the fill record names the thesis receipt "
    "inside its own hashed text, so the binding is part of the committed "
    "record. The records are submitter-reported: Zambo does not witness "
    "the trade, and the packet proves the saved records were not changed "
    "after they were saved. It never proves a fill happened, a return was "
    "earned, or a strategy works; fills reconcile at the broker against "
    "the order ID or on-chain against the transaction hash. Writing "
    "records needs Zambo work access (free 72-hour trial, or Day Pass "
    "$0.99/24h, Zambo Pass $29/30 days, Lifetime $250). If access is "
    "missing, this tool returns the access door exactly as Zambo served "
    "it instead of hiding it. This tool never creates a trial, never asks "
    "for an email, and never pays anything."
)

VERIFY_DESCRIPTION = (
    "Verify a Zambo trading record for free, with no key: fetch the public "
    "receipt record, recompute its SHA-256 digest over the canonical bytes "
    "locally, and report match or mismatch per record, plus the checklist "
    "for reconciling the reported fill at the broker or on-chain. The "
    "records it checks are submitter-reported. A match proves the saved "
    "record was not changed after it was saved; it does not prove the "
    "trade happened. Accepts a receipt id, a verify/record URL, or a "
    "whole track-record packet from certify_trade_record."
)

TOOLS = [
    {
        "name": "certify_trade_record",
        "description": CERTIFY_DESCRIPTION,
        "inputSchema": {
            "type": "object",
            "required": ["thesis", "fill", "executor_identity"],
            "properties": {
                "thesis": {
                    "type": "object",
                    "required": ["asset", "side", "reasoning"],
                    "properties": {
                        "asset": {"type": "string"},
                        "side": {"type": "string", "enum": ["buy", "sell"]},
                        "reasoning": {"type": "string"},
                        "intended_size": {"type": "string"},
                        "strategy": {"type": "string"},
                    },
                },
                "fill": {
                    "type": "object",
                    "required": ["quantity", "price", "mode"],
                    "properties": {
                        "quantity": {"type": "string"},
                        "price": {"type": "string"},
                        "fees": {"type": "string"},
                        "mode": {"type": "string", "enum": ["paper", "live"]},
                        "broker": {"type": "string"},
                        "broker_order_id": {"type": "string"},
                        "network": {"type": "string"},
                        "tx_hash": {"type": "string"},
                        "filled_at": {"type": "string"},
                    },
                    "description": (
                        "The reported order/fill. Must carry broker_order_id, "
                        "or network + tx_hash: a fill with no checkable "
                        "reference reconciles nowhere and is refused."
                    ),
                },
                "executor_identity": {
                    "type": "string",
                    "description": "Agent or operator identity reporting the records, stored on the journal entries.",
                },
                "receipt_visibility": {
                    "type": "string",
                    "enum": ["public", "private"],
                    "default": "public",
                    "description": "Public records verify for anyone with the link. Private records return bearer links; keep them secret.",
                },
                "zambo_key": {
                    "type": "string",
                    "description": "Optional Zambo access key (trial or pass) if the caller already holds one. Passed to Zambo only; never logged or stored.",
                },
            },
        },
    },
    {
        "name": "verify_trade_record",
        "description": VERIFY_DESCRIPTION,
        "inputSchema": {
            "type": "object",
            "properties": {
                "receipt_id": {"type": "string"},
                "verify_url": {"type": "string"},
                "packet": {
                    "type": "object",
                    "description": "A track-record packet object returned by certify_trade_record.",
                },
                "packet_json": {
                    "type": "string",
                    "description": "The same packet as a JSON string.",
                },
            },
        },
    },
]


def _text_result(text: str, structured: Optional[Dict[str, Any]] = None, is_error: bool = False) -> Dict[str, Any]:
    result: Dict[str, Any] = {"content": [{"type": "text", "text": text}], "isError": is_error}
    if structured is not None:
        result["structuredContent"] = structured
    return result


def handle_certify(args: Dict[str, Any]) -> Dict[str, Any]:
    options = CertifierOptions(zambo_key=args.get("zambo_key"))
    client = ZamboWriteClient(options)
    try:
        outcome = certify(
            thesis=args["thesis"],
            fill=args["fill"],
            executor_identity=args["executor_identity"],
            receipt_visibility=args.get("receipt_visibility", "public"),
            client=client,
        )
    except ValueError as error:
        return _text_result(f"certify_trade_record refused: {error}", is_error=True)
    except Exception as error:
        return _text_result(f"certify_trade_record failed: {error}", is_error=True)
    if outcome["status"] == "access_required":
        door = outcome["access_door"]
        text = (
            "Certification did not complete: Zambo work access is required.\n"
            f"Day Pass: {door['day_pass']} (prepared request "
            f"{door['day_pass_request_id']}, checkout: {door['day_pass_checkout_url']})\n"
            f"Zambo Pass: {door['zambo_pass']}. Lifetime: {door['lifetime']}.\n"
            f"Trial: {door['trial']}\n"
            "Nothing was charged. This tool never creates a trial, never "
            "asks for an email, and never pays."
        )
        return _text_result(text, structured=outcome, is_error=True)
    return _text_result(outcome["summary"], structured=outcome)


def handle_verify(args: Dict[str, Any]) -> Dict[str, Any]:
    packet: Optional[Dict[str, Any]] = None
    if isinstance(args.get("packet"), dict):
        packet = args["packet"]
    elif args.get("packet_json"):
        try:
            packet = json.loads(args["packet_json"])
        except json.JSONDecodeError as error:
            return _text_result(f"verify_trade_record failed: packet_json is not valid JSON: {error}", is_error=True)
    receipt_ids: list = []
    if packet:
        receipt_ids = packet_receipt_ids(packet)
    elif args.get("receipt_id"):
        rid = extract_receipt_id(args["receipt_id"])
        if rid:
            receipt_ids = [rid]
    elif args.get("verify_url"):
        rid = extract_receipt_id(args["verify_url"])
        if rid:
            receipt_ids = [rid]
    if not receipt_ids:
        return _text_result(
            "verify_trade_record needs a receipt_id, a verify_url, or a packet from certify_trade_record.",
            is_error=True,
        )
    try:
        verdict = verify_receipts(receipt_ids, packet=packet)
    except Exception as error:
        return _text_result(f"verify_trade_record failed: {error}", is_error=True)
    lines = [f"Overall: {verdict['overall'].upper()}"]
    for record in verdict["records"]:
        label = record.get("role") or record["receipt_id"]
        lines.append(f"- {label}: {record['status'].upper()} - {record['detail']}")
    lines.append(verdict["honesty"]["proves"])
    lines.append(verdict["honesty"]["does_not_prove"])
    return _text_result("\n".join(lines), structured=verdict)


def handle_request(request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    method = request.get("method")
    request_id = request.get("id")
    if method == "initialize":
        result = {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": (
                "Two tools. certify_trade_record binds a trading agent's "
                "pre-trade thesis to its reported fill as linked AER-1 "
                "verifiable receipts on Zambo and returns one portable "
                "track-record packet. verify_trade_record checks any "
                "packet or receipt for free, with no key, by recomputing "
                "the SHA-256 digest locally. Records are submitter-"
                "reported; a packet proves the saved records were not "
                "changed, never that a fill happened."
            ),
        }
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = request.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "certify_trade_record":
            return {"jsonrpc": "2.0", "id": request_id, "result": handle_certify(args)}
        if name == "verify_trade_record":
            return {"jsonrpc": "2.0", "id": request_id, "result": handle_verify(args)}
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32602, "message": f"unknown tool: {name}"},
        }
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": -32601, "message": f"method not found: {method}"},
    }


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = handle_request(request)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
