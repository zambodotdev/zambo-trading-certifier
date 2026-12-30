"""Free, keyless verification of Zambo trading records.

Verification fetches the public receipt record from
``https://zambo.dev/api/receipts/<id>`` and recomputes the SHA-256 digest
over the record's canonical bytes locally. The recompute is done here, on
the caller's machine, not taken from the server's own verdict: the server's
``verification_status`` is reported too, but labelled as server-reported.

A match proves the saved record was not changed after it was saved. It
does not prove the trade happened. A reported fill reconciles where fills
are proven: at the broker against the order ID, or on-chain against the
transaction hash. Every result this module returns carries that boundary.
"""

from __future__ import annotations

import base64
import hashlib
import json
import urllib.request
from typing import Any, Callable, Dict, List, Optional

RECORD_API_BASE = "https://zambo.dev/api/receipts/"
PROOF_URL_BASE = "https://zambo.dev/r/"

HONESTY = {
    "proves": (
        "Each MATCH below proves the saved record was not changed after it "
        "was saved: the SHA-256 digest recomputed locally over the record's "
        "canonical bytes equals the digest committed on the receipt."
    ),
    "does_not_prove": (
        "Verification does not prove any trade happened. The records are "
        "submitter-reported; Zambo did not witness the thesis, the order, or "
        "the fill. Confirm the fill at the broker against the order ID, or "
        "on-chain against the transaction hash."
    ),
    "standard": "AER-1, the open standard for AI agent execution receipts.",
}


class VerifyError(Exception):
    """Raised when a record cannot be fetched or has no committed digest."""


def _default_fetcher(url: str) -> Dict[str, Any]:
    """GET a public receipt record. Prefers ``requests`` when importable
    (the transport that works from agent hosts behind egress proxies);
    falls back to urllib so the package stays dependency-free."""
    try:
        import requests

        resp = requests.get(url, headers={"Accept": "application/json"}, timeout=30)
        if resp.status_code == 404:
            raise VerifyError(f"no public receipt record at {url} (HTTP 404)")
        if resp.status_code >= 400:
            raise VerifyError(f"receipt fetch failed: HTTP {resp.status_code}")
        return resp.json()
    except ImportError:
        request = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as error:
            raise VerifyError(f"receipt fetch failed: {error}") from error


def recompute_digest(
    record: Dict[str, Any], receipt_id: Optional[str] = None
) -> Dict[str, Any]:
    """Recompute the SHA-256 digest over a receipt record's canonical bytes.

    Returns a verdict dict naming the receipt. ``status`` is one of:
    ``match``, ``mismatch`` (the record was changed after it was saved, or
    the bytes served are not the bytes committed), or ``withheld`` (the
    canonical bytes are not public, so no local recompute is possible).

    The receipt is named by the id it was fetched under when known: the
    record body's own ``id`` field is an internal id, not the receipt id
    (observed live on production, 2026-12-30). The audit_url carries the
    receipt id and is the fallback.
    """
    if receipt_id is None:
        receipt_id = extract_receipt_id(record.get("audit_url") or "") or (
            record.get("receipt_id") or record.get("id") or "unknown"
        )
    expected = record.get("output_hash")
    result: Dict[str, Any] = {
        "receipt_id": receipt_id,
        "expected_output_hash": expected,
        "server_verification_status": record.get("verification_status"),
        "provenance_class": record.get("provenance_class"),
        "submitted_at": record.get("submitted_at"),
        "proof_url": f"{PROOF_URL_BASE}{receipt_id}",
        "record_url": f"{RECORD_API_BASE}{receipt_id}",
    }
    canonical_b64 = record.get("canonical_bytes")
    if not canonical_b64 or record.get("canonical_bytes_withheld_for_privacy"):
        result["status"] = "withheld"
        result["detail"] = (
            "Canonical bytes are not public for this record, so the digest "
            "cannot be recomputed locally. Open it through its private "
            "bearer link to check it."
        )
        return result
    if not expected:
        raise VerifyError(f"receipt {receipt_id} carries no output_hash")
    raw = base64.b64decode(canonical_b64)
    actual = "sha256:" + hashlib.sha256(raw).hexdigest()
    result["recomputed_output_hash"] = actual
    if actual == expected:
        result["status"] = "match"
        result["detail"] = "Local recompute matches the committed digest."
    else:
        result["status"] = "mismatch"
        result["detail"] = (
            f"MISMATCH on receipt {receipt_id}: the bytes served now hash to "
            f"{actual}, but the receipt committed {expected}. The record was "
            "changed after it was saved, or the bytes served are not the "
            "bytes committed. Do not rely on this record."
        )
    return result


def extract_receipt_id(value: str) -> Optional[str]:
    """Pull a receipt id out of a bare id, a proof URL, or a record URL."""
    import re

    match = re.search(
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
        value or "",
    )
    return match.group(0) if match else None


def reconciliation_checklist(packet: Optional[Dict[str, Any]]) -> List[str]:
    """The checks a reviewer runs where the money actually moved. Built from
    the packet's own fields when a packet is supplied."""
    steps: List[str] = []
    thesis = (packet or {}).get("thesis") or {}
    fill = (packet or {}).get("fill") or {}
    if thesis:
        steps.append(
            "Timing: the thesis receipt's submitted_at must precede the "
            "reported fill. A thesis recorded after the move is not a call."
        )
    if fill.get("tx_hash"):
        steps.append(
            f"On-chain: open transaction {fill['tx_hash']} on "
            f"{fill.get('network', 'the named chain')} in a block explorer. "
            "Compare asset, side, quantity, and value against the fill "
            "record. The chain confirms the movement; the receipt binds the "
            "claim to this exact hash, so the reference cannot be swapped "
            "for a more convenient one later."
        )
    if fill.get("broker_order_id"):
        broker = fill.get("broker") or "the broker"
        steps.append(
            f"At the broker: look up order {fill['broker_order_id']} at "
            f"{broker}. Compare asset, side, quantity, price, and fees "
            "against the fill record."
        )
    if thesis and fill:
        steps.append(
            "Consistency: the fill's asset, side, and size should match the "
            "thesis recorded before it. A fill with no earlier thesis "
            "receipt is an unrecorded call, whatever its result."
        )
    steps.append(
        "Completeness is the seller's practice, not the format: a packet "
        "covers the trades it records. Ask for the full packet series, not "
        "one winning packet."
    )
    return steps


def verify_receipts(
    receipt_ids: List[str],
    packet: Optional[Dict[str, Any]] = None,
    fetcher: Optional[Callable[[str], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Verify each receipt id and return the full verdict structure."""
    fetch = fetcher or _default_fetcher
    records: List[Dict[str, Any]] = []
    for receipt_id in receipt_ids:
        record = fetch(f"{RECORD_API_BASE}{receipt_id}")
        verdict = recompute_digest(record, receipt_id=receipt_id)
        # Name the role when the packet tells us which record this is.
        if packet:
            for role in ("thesis", "fill"):
                if (packet.get(role) or {}).get("receipt_id") == receipt_id:
                    verdict["role"] = role
            for entry in packet.get("journal") or []:
                if entry.get("receipt_id") == receipt_id:
                    verdict["role"] = f"journal:{entry.get('event', 'entry')}"
        records.append(verdict)
    statuses = [r["status"] for r in records]
    if all(s == "match" for s in statuses):
        overall = "match"
    elif any(s == "mismatch" for s in statuses):
        overall = "mismatch"
    else:
        overall = "partial"
    return {
        "overall": overall,
        "records": records,
        "reconciliation_checklist": reconciliation_checklist(packet),
        "honesty": HONESTY,
    }


def packet_receipt_ids(packet: Dict[str, Any]) -> List[str]:
    ids: List[str] = []
    for role in ("thesis", "fill"):
        rid = (packet.get(role) or {}).get("receipt_id")
        if rid:
            ids.append(rid)
    for entry in packet.get("journal") or []:
        rid = entry.get("receipt_id")
        if rid:
            ids.append(rid)
    return ids
